from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import httpx
import pytest

from wms_common.objectstore import (
    EMPTY_SHA256,
    MemoryObjectStore,
    ObjectStoreError,
    S3Config,
    S3ObjectStore,
    sign_v4,
)

# The "GET object" example from the AWS Signature V4 documentation for S3.
AWS_ACCESS = "AKIAIOSFODNN7EXAMPLE"
AWS_SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"


def test_signature_matches_the_aws_documentation_example() -> None:
    headers = sign_v4(
        method="GET",
        url="https://examplebucket.s3.amazonaws.com/test.txt",
        headers={"Range": "bytes=0-9"},
        payload_sha256=EMPTY_SHA256,
        access_key=AWS_ACCESS,
        secret_key=AWS_SECRET,
        region="us-east-1",
        now=datetime(2013, 5, 24, tzinfo=UTC),
    )
    assert headers["x-amz-date"] == "20130524T000000Z"
    assert headers["Authorization"] == (
        "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, "
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, "
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )


def _config(endpoint: str = "http://store:8333") -> S3Config:
    return S3Config(endpoint, "us-east-1", "key", "secret", {"branding": "wms-branding"})


async def test_put_get_delete_use_path_style_signed_requests() -> None:
    seen: list[httpx.Request] = []
    stored: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if request.method == "PUT":
            stored[path] = request.content
            return httpx.Response(200)
        if request.method == "GET":
            if path not in stored:
                return httpx.Response(404)
            return httpx.Response(200, content=stored[path], headers={"content-type": "image/png"})
        stored.pop(path, None)
        return httpx.Response(204)

    store = S3ObjectStore(_config(), httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await store.put("wms-branding", "tenants/t1/logo-ab.png", b"png", "image/png")
    got = await store.get("wms-branding", "tenants/t1/logo-ab.png")
    assert got is not None and got.data == b"png" and got.content_type == "image/png"
    await store.delete("wms-branding", "tenants/t1/logo-ab.png")
    assert await store.get("wms-branding", "tenants/t1/logo-ab.png") is None

    put = seen[0]
    assert str(put.url) == "http://store:8333/wms-branding/tenants/t1/logo-ab.png"
    assert put.headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=key/")
    assert "content-type" in put.headers["authorization"]


async def test_errors_are_reported_without_secrets() -> None:
    def refuse(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    store = S3ObjectStore(_config(), httpx.AsyncClient(transport=httpx.MockTransport(refuse)))
    with pytest.raises(ObjectStoreError, match="HTTP 403") as caught:
        await store.put("wms-branding", "k", b"x", "image/png")
    assert "secret" not in str(caught.value)
    assert "secret" not in repr(_config())


async def test_memory_store_round_trip() -> None:
    store = MemoryObjectStore()
    await store.put("b", "k", b"data", "image/png")
    assert (await store.get("b", "k")) is not None
    await store.delete("b", "k")
    assert await store.get("b", "k") is None


@pytest.mark.skipif(not os.environ.get("TEST_S3_ENDPOINT"), reason="TEST_S3_ENDPOINT not set")
async def test_round_trip_against_a_real_s3_endpoint() -> None:
    config = S3Config(
        os.environ["TEST_S3_ENDPOINT"],
        os.environ.get("TEST_S3_REGION", "us-east-1"),
        os.environ["TEST_S3_ACCESS_KEY"],
        os.environ["TEST_S3_SECRET_KEY"],
    )
    bucket = os.environ.get("TEST_S3_BUCKET", "wms-branding")
    key = f"tests/{uuid.uuid4().hex}/file name.bin"
    store = S3ObjectStore(config)
    try:
        await store.put(bucket, key, b"\x00\x01payload", "application/octet-stream")
        got = await store.get(bucket, key)
        assert got is not None and got.data == b"\x00\x01payload"
        await store.delete(bucket, key)
        assert await store.get(bucket, key) is None
    finally:
        await store.aclose()
