"""Calling the GST e-invoice portal (IRP): authenticate, register an invoice (IRN), e-way bill by IRN.

``nic_irp`` talks to the NIC IRP directly with its encryption: a random 32-byte app key and the password are
encrypted with NIC's RSA public key; the session key (SEK) that comes back is AES-256-ECB-encrypted with the
app key, and every request and response body is AES-256-ECB-encrypted with the SEK. ``gsp`` sends the same
NIC-shaped requests in plain JSON to a GSP that handles the encryption (and its own credentials) for us.

Credentials are read from OpenBao (``secret/wms/<env>/einvoice/<tenant>``) and only ever held in memory:
``client_id``, ``client_secret``, ``username``, ``password`` (or ``<GSTIN>_username`` / ``<GSTIN>_password``
when each registration has its own API user) and ``public_key`` (NIC's PEM key for the mode in use).
"""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from cryptography.hazmat.primitives import padding, serialization
from cryptography.hazmat.primitives.asymmetric import padding as asymmetric
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from wms_common.openbao import OpenBaoClient, OpenBaoError

SANDBOX_URL = "https://einv-apisandbox.nic.in"
AUTH_PATH = "/eivital/v1.04/auth"
INVOICE_PATH = "/eicore/v1.03/Invoice"
EWAY_PATH = "/eiewb/v1.03/ewaybill"
IST = ZoneInfo("Asia/Kolkata")
DUPLICATE_IRN = "2150"


class PortalError(Exception):
    """``retryable`` failures (network, portal down) are retried and dead-lettered; others need a person."""

    def __init__(self, code: str, detail: str, *, retryable: bool = False, info: Any = None) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.retryable = retryable
        self.info = info

    def problem(self) -> dict[str, Any]:
        return {"code": self.code, "detail": self.detail[:1000]}


@dataclass(frozen=True)
class Registration:
    """One ``einvoice_settings`` row: how a GSTIN reaches the portal."""

    gstin: str
    provider: str
    gsp_name: str | None
    mode: str
    enabled: bool
    eway_enabled: bool
    eway_threshold: Decimal
    api_base_url: str | None

    @property
    def base_url(self) -> str | None:
        if self.api_base_url:
            return self.api_base_url.rstrip("/")
        # production (and every GSP) is configured explicitly; only NIC's sandbox has a well-known address
        return SANDBOX_URL if self.provider == "nic_irp" and self.mode == "sandbox" else None


@dataclass(frozen=True)
class Credentials:
    client_id: str
    client_secret: str
    username: str
    password: str
    public_key: str | None

    @classmethod
    def from_secret(cls, data: dict[str, str], gstin: str) -> Credentials:
        missing = [k for k in ("client_id", "client_secret") if not data.get(k)]
        username = data.get(f"{gstin}_username") or data.get("username") or ""
        password = data.get(f"{gstin}_password") or data.get("password") or ""
        if not username or not password:
            missing.append("username/password")
        if missing:
            raise PortalError("EINVOICE_NO_CREDENTIALS", f"Credentials lack {', '.join(missing)}")
        return cls(data["client_id"], data["client_secret"], username, password, data.get("public_key"))


class Portal(Protocol):
    async def aclose(self) -> None: ...

    async def ping(self) -> None: ...

    async def register_invoice(self, document: dict[str, Any]) -> dict[str, Any]: ...

    async def eway_by_irn(self, request: dict[str, Any]) -> dict[str, Any]: ...


PortalFactory = Callable[[Registration, Credentials, float], Portal]


class Secrets(Protocol):
    async def read(self, tenant_id: UUID) -> dict[str, str] | None: ...


class OpenBaoSecrets:
    """``None`` when the tenant has no credentials (or OpenBao is not wired, as in API-only tests)."""

    def __init__(self, client: OpenBaoClient | None, env: str) -> None:
        self._client = client
        self._env = env

    async def read(self, tenant_id: UUID) -> dict[str, str] | None:
        if self._client is None:
            return None
        try:
            return await self._client.read(f"wms/{self._env}/einvoice/{tenant_id}")
        except OpenBaoError:
            return None


# --- NIC encryption ------------------------------------------------------------------------------------


def aes_encrypt(key: bytes, data: bytes) -> str:
    padder = padding.PKCS7(128).padder()
    padded = padder.update(data) + padder.finalize()
    # the portal mandates AES-256 in ECB mode for its payloads
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()  # noqa: S305
    return base64.b64encode(encryptor.update(padded) + encryptor.finalize()).decode()


def aes_decrypt(key: bytes, data: str) -> bytes:
    decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()  # noqa: S305
    padded = decryptor.update(base64.b64decode(data)) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(padded) + unpadder.finalize()


def rsa_encrypt(public_key_pem: str, data: bytes) -> str:
    key = serialization.load_pem_public_key(public_key_pem.encode())
    if not isinstance(key, RSAPublicKey):
        raise PortalError("EINVOICE_BAD_KEY", "The portal public key is not an RSA key")
    return base64.b64encode(key.encrypt(data, asymmetric.PKCS1v15())).decode()


def portal_time(value: str | None) -> datetime | None:
    """The portal answers in Indian time, ``2026-10-09 18:30:00``."""
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%d/%m/%Y %I:%M:%S %p", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


class NicPortal:
    """One authenticated session per instance; build a new one per job (tokens last six hours)."""

    def __init__(
        self,
        registration: Registration,
        credentials: Credentials,
        timeout_s: float,
        *,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        base = registration.base_url
        if base is None:
            raise PortalError("EINVOICE_NO_URL", "Set the portal address for this provider and mode")
        self._encrypted = registration.provider == "nic_irp"
        if self._encrypted and not credentials.public_key:
            raise PortalError("EINVOICE_NO_CREDENTIALS", "Credentials lack the portal's public_key")
        self._reg = registration
        self._cred = credentials
        self._http = http or httpx.AsyncClient(base_url=base, timeout=timeout_s)
        self._owns_http = http is None
        self._token: str | None = None
        self._sek: bytes | None = None

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {
            "client_id": self._cred.client_id,
            "client_secret": self._cred.client_secret,
            "Gstin": self._reg.gstin,
            "Content-Type": "application/json",
        }
        if self._token:
            headers.update(user_name=self._cred.username, AuthToken=self._token)
        return headers

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._http.post(path, json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            raise PortalError(
                "EINVOICE_UNREACHABLE", f"The portal did not answer: {exc}", retryable=True
            ) from exc
        if response.status_code >= 500 or response.status_code == 429:
            raise PortalError("EINVOICE_UNAVAILABLE", f"Portal HTTP {response.status_code}", retryable=True)
        try:
            answer = response.json()
        except ValueError as exc:
            raise PortalError("EINVOICE_BAD_ANSWER", f"Portal HTTP {response.status_code}, not JSON") from exc
        if not isinstance(answer, dict):
            raise PortalError("EINVOICE_BAD_ANSWER", "Unexpected portal answer")
        if str(answer.get("Status")) != "1":
            errors = answer.get("ErrorDetails") or []
            first = errors[0] if errors and isinstance(errors[0], dict) else {}
            code = str(first.get("ErrorCode") or response.status_code)
            message = "; ".join(
                f"{e.get('ErrorCode')}: {e.get('ErrorMessage')}" for e in errors if isinstance(e, dict)
            )
            raise PortalError(code, message or "The portal refused the request", info=answer.get("InfoDtls"))
        return answer

    async def ping(self) -> None:
        """Authenticate: proves the credentials, the key and the address."""
        app_key = os.urandom(32)
        login: dict[str, Any] = {"UserName": self._cred.username, "Password": self._cred.password}
        if self._encrypted:
            login.update(AppKey=base64.b64encode(app_key).decode(), ForceRefreshAccessToken=False)
            body = {"Data": rsa_encrypt(self._cred.public_key or "", json.dumps(login).encode())}
        else:
            body = login
        data = (await self._post(AUTH_PATH, body)).get("Data") or {}
        token = data.get("AuthToken")
        if not token:
            raise PortalError("EINVOICE_BAD_ANSWER", "The portal returned no token")
        self._token = str(token)
        if self._encrypted:
            try:
                self._sek = aes_decrypt(app_key, str(data["Sek"]))
            except (KeyError, ValueError) as exc:
                raise PortalError("EINVOICE_BAD_ANSWER", "The portal returned no usable session key") from exc

    async def _call(self, path: str, request: dict[str, Any]) -> dict[str, Any]:
        if self._token is None:
            await self.ping()
        raw = json.dumps(request, separators=(",", ":")).encode()
        body: dict[str, Any] = {"Data": aes_encrypt(self._sek or b"", raw)} if self._encrypted else request
        data = (await self._post(path, body)).get("Data")
        if self._encrypted and isinstance(data, str):
            decoded = json.loads(aes_decrypt(self._sek or b"", data))
        else:
            decoded = json.loads(data) if isinstance(data, str) else data
        if not isinstance(decoded, dict):
            raise PortalError("EINVOICE_BAD_ANSWER", "Unexpected portal answer")
        return decoded

    async def register_invoice(self, document: dict[str, Any]) -> dict[str, Any]:
        try:
            return await self._call(INVOICE_PATH, document)
        except PortalError as exc:
            # registered before (a retry after a lost answer): the portal tells which IRN it has
            if exc.code == DUPLICATE_IRN and isinstance(exc.info, list):
                for info in exc.info:
                    desc = info.get("Desc") if isinstance(info, dict) else None
                    if isinstance(desc, dict) and desc.get("Irn"):
                        return {**desc, "Duplicate": True}
            raise

    async def eway_by_irn(self, request: dict[str, Any]) -> dict[str, Any]:
        return await self._call(EWAY_PATH, request)


def nic_portal(registration: Registration, credentials: Credentials, timeout_s: float) -> Portal:
    return NicPortal(registration, credentials, timeout_s)
