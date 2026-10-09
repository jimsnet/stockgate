"""S3-compatible object storage (SeaweedFS in every environment; any S3 API works).

Only the operations the services need (put, get, delete, list) over plain HTTPS with AWS Signature V4, so no
AWS SDK ships in the images. Path-style addressing (``<endpoint>/<bucket>/<key>``), which SeaweedFS and
MinIO-style stores expect. Credentials come from OpenBao (``secret/wms/<env>/s3``).
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree

import httpx

from .openbao import OpenBaoClient

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_UNRESERVED = "-_.~"


class ObjectStoreError(RuntimeError):
    pass


@dataclass(frozen=True)
class S3Config:
    endpoint: str
    region: str
    access_key: str
    secret_key: str = field(repr=False)
    buckets: dict[str, str] = field(default_factory=dict)

    def bucket(self, purpose: str) -> str:
        try:
            return self.buckets[purpose]
        except KeyError:
            raise ObjectStoreError(f"no bucket configured for {purpose!r}") from None


async def load_s3_config(openbao: OpenBaoClient, env: str) -> S3Config:
    data = await openbao.read(f"wms/{env}/s3")
    return S3Config(
        endpoint=data["endpoint"].rstrip("/"),
        region=data.get("region") or "us-east-1",
        access_key=data["access_key"],
        secret_key=data["secret_key"],
        buckets={k.removeprefix("bucket_"): v for k, v in data.items() if k.startswith("bucket_")},
    )


@dataclass(frozen=True)
class StoredObject:
    data: bytes
    content_type: str
    etag: str | None = None


@dataclass(frozen=True)
class ListedObject:
    key: str
    last_modified: datetime


class ObjectStore(Protocol):
    async def put(self, bucket: str, key: str, data: bytes, content_type: str) -> None: ...

    async def get(self, bucket: str, key: str) -> StoredObject | None: ...

    async def delete(self, bucket: str, key: str) -> None: ...

    async def list_objects(self, bucket: str, prefix: str) -> list[ListedObject]: ...


# --- Signature V4 ---------------------------------------------------------------------------------


def _hmac(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode(), hashlib.sha256).digest()


def sign_v4(
    *,
    method: str,
    url: str,
    headers: dict[str, str],
    payload_sha256: str,
    access_key: str,
    secret_key: str,
    region: str,
    now: datetime,
    service: str = "s3",
) -> dict[str, str]:
    """Headers to add to a request: ``x-amz-date``, ``x-amz-content-sha256`` and ``Authorization``.

    Every header in ``headers`` is signed (``host`` is derived from the URL when missing).
    """
    parts = urlsplit(url)
    amz_date = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    date = amz_date[:8]
    signed: dict[str, str] = {k.lower(): " ".join(v.split()) for k, v in headers.items()}
    signed.setdefault("host", parts.netloc)
    signed["x-amz-content-sha256"] = payload_sha256
    signed["x-amz-date"] = amz_date
    names = sorted(signed)

    query = sorted(
        (quote(unquote(k), safe=_UNRESERVED), quote(unquote(v), safe=_UNRESERVED))
        for k, _, v in (pair.partition("=") for pair in parts.query.split("&") if pair)
    )
    canonical_request = "\n".join(
        [
            method.upper(),
            quote(parts.path or "/", safe="/" + _UNRESERVED),
            "&".join(f"{k}={v}" for k, v in query),
            "".join(f"{name}:{signed[name]}\n" for name in names),
            ";".join(names),
            payload_sha256,
        ]
    )
    scope = f"{date}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical_request.encode()).hexdigest()]
    )
    key = _hmac(_hmac(_hmac(_hmac(f"AWS4{secret_key}".encode(), date), region), service), "aws4_request")
    signature = hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_sha256,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
            f"SignedHeaders={';'.join(names)}, Signature={signature}"
        ),
    }


class S3ObjectStore:
    def __init__(self, config: S3Config, http: httpx.AsyncClient | None = None) -> None:
        self._config = config
        self._owns_http = http is None
        self._http = http or httpx.AsyncClient(timeout=10.0)

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    def _url(self, bucket: str, key: str) -> str:
        return f"{self._config.endpoint}/{quote(bucket, safe='')}/{quote(key, safe='/' + _UNRESERVED)}"

    async def _send(
        self,
        method: str,
        bucket: str,
        key: str,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        *,
        url: str | None = None,
    ) -> httpx.Response:
        url = url or self._url(bucket, key)
        extra = dict(headers or {})
        extra.update(
            sign_v4(
                method=method,
                url=url,
                headers=extra,
                payload_sha256=hashlib.sha256(body).hexdigest() if body else EMPTY_SHA256,
                access_key=self._config.access_key,
                secret_key=self._config.secret_key,
                region=self._config.region,
                now=datetime.now(UTC),
            )
        )
        try:
            return await self._http.request(method, url, content=body or None, headers=extra)
        except httpx.HTTPError as exc:
            raise ObjectStoreError(f"object store unreachable ({method} {bucket})") from exc

    async def put(self, bucket: str, key: str, data: bytes, content_type: str) -> None:
        response = await self._send("PUT", bucket, key, data, {"content-type": content_type})
        if response.status_code not in (200, 201):
            raise ObjectStoreError(f"PUT {bucket}/{key} failed (HTTP {response.status_code})")

    async def get(self, bucket: str, key: str) -> StoredObject | None:
        response = await self._send("GET", bucket, key)
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ObjectStoreError(f"GET {bucket}/{key} failed (HTTP {response.status_code})")
        return StoredObject(
            data=response.content,
            content_type=response.headers.get("content-type", "application/octet-stream"),
            etag=response.headers.get("etag"),
        )

    async def delete(self, bucket: str, key: str) -> None:
        response = await self._send("DELETE", bucket, key)
        if response.status_code not in (200, 204, 404):
            raise ObjectStoreError(f"DELETE {bucket}/{key} failed (HTTP {response.status_code})")

    async def list_objects(self, bucket: str, prefix: str) -> list[ListedObject]:
        """Every object under ``prefix`` (ListObjectsV2, paged by ``start-after``)."""
        found: list[ListedObject] = []
        after = ""
        while True:
            query = f"list-type=2&max-keys=1000&prefix={quote(prefix, safe=_UNRESERVED)}"
            if after:
                query += f"&start-after={quote(after, safe=_UNRESERVED)}"
            url = f"{self._config.endpoint}/{quote(bucket, safe='')}?{query}"
            response = await self._send("GET", bucket, "", url=url)
            if response.status_code != 200:
                raise ObjectStoreError(f"LIST {bucket}/{prefix} failed (HTTP {response.status_code})")
            page, truncated = _listing(response.content)
            found.extend(page)
            if not truncated or not page:
                return found
            after = page[-1].key


def _listing(xml: bytes) -> tuple[list[ListedObject], bool]:
    # the store's own response; local names so any S3 namespace version parses
    root = ElementTree.fromstring(xml)  # noqa: S314
    objects: list[ListedObject] = []
    truncated = False
    for node in root:
        name = node.tag.rsplit("}", 1)[-1]
        if name == "IsTruncated":
            truncated = (node.text or "").strip().lower() == "true"
        elif name == "Contents":
            fields = {child.tag.rsplit("}", 1)[-1]: (child.text or "") for child in node}
            modified = datetime.fromisoformat(fields["LastModified"].replace("Z", "+00:00"))
            objects.append(ListedObject(fields["Key"], modified))
    return objects, truncated


class MemoryObjectStore:
    """In-process store for tests."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], StoredObject] = {}
        self.modified: dict[tuple[str, str], datetime] = {}

    async def put(self, bucket: str, key: str, data: bytes, content_type: str) -> None:
        self.objects[(bucket, key)] = StoredObject(data, content_type, hashlib.md5(data).hexdigest())  # noqa: S324
        self.modified[(bucket, key)] = datetime.now(UTC)

    async def get(self, bucket: str, key: str) -> StoredObject | None:
        return self.objects.get((bucket, key))

    async def delete(self, bucket: str, key: str) -> None:
        self.objects.pop((bucket, key), None)
        self.modified.pop((bucket, key), None)

    async def list_objects(self, bucket: str, prefix: str) -> list[ListedObject]:
        return sorted(
            (
                ListedObject(key, self.modified[(b, key)])
                for b, key in self.objects
                if b == bucket and key.startswith(prefix)
            ),
            key=lambda o: o.key,
        )
