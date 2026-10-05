"""OpenBao client (AppRole login, KV v2 reads).

Each service holds only its own AppRole, so it can read only the secret paths its policy grants
(``infra/openbao/policies``). Tokens are short-lived; a 403 triggers one re-login.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)


class OpenBaoError(RuntimeError):
    pass


@dataclass(frozen=True)
class DbCredentials:
    host: str
    port: int
    database: str
    schema: str
    owner_username: str
    owner_password: str = ""
    app_username: str = ""
    app_password: str = ""


def read_approle_files(directory: str) -> tuple[str, str]:
    base = Path(directory)
    try:
        return (base / "role_id").read_text().strip(), (base / "secret_id").read_text().strip()
    except OSError as exc:
        raise OpenBaoError(f"AppRole credentials not readable in {directory}") from exc


class OpenBaoClient:
    def __init__(
        self,
        addr: str,
        role_id: str,
        secret_id: str,
        *,
        http: httpx.AsyncClient | None = None,
        kv_mount: str = "secret",
    ) -> None:
        self._owns_http = http is None
        self._http = http or httpx.AsyncClient(base_url=addr, timeout=5.0)
        self._role_id = role_id
        self._secret_id = secret_id
        self._mount = kv_mount
        self._token: str | None = None

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def login(self) -> None:
        response = await self._http.post(
            "/v1/auth/approle/login", json={"role_id": self._role_id, "secret_id": self._secret_id}
        )
        if response.status_code != 200:
            raise OpenBaoError(f"AppRole login failed (HTTP {response.status_code})")
        self._token = response.json()["auth"]["client_token"]

    async def login_with_retry(self, timeout_s: float) -> None:
        """OpenBao may still be starting/unsealing when a service boots; wait instead of crashing."""
        deadline = time.monotonic() + timeout_s
        delay = 1.0
        while True:
            try:
                await self.login()
                return
            except (httpx.HTTPError, OpenBaoError) as exc:
                if time.monotonic() + delay > deadline:
                    raise OpenBaoError("OpenBao not available before startup timeout") from exc
                logger.info("waiting for OpenBao", extra={"retry_in_s": delay})
                await asyncio.sleep(delay)
                delay = min(delay * 2, 8.0)

    async def read(self, path: str) -> dict[str, str]:
        """Read ``secret/data/<path>`` (KV v2) and return its key/value pairs."""
        for attempt in (1, 2):
            if self._token is None:
                await self.login()
            response = await self._http.get(
                f"/v1/{self._mount}/data/{path}", headers={"X-Vault-Token": self._token or ""}
            )
            if response.status_code == 403 and attempt == 1:
                self._token = None  # expired token; permission-denied on a path fails again on retry
                continue
            if response.status_code == 404:
                raise OpenBaoError(f"secret not found: {path}")
            if response.status_code != 200:
                raise OpenBaoError(f"cannot read {path} (HTTP {response.status_code})")
            return {k: str(v) for k, v in response.json()["data"]["data"].items()}
        raise OpenBaoError(f"cannot read {path}: access denied")

    async def db_credentials(self, env: str, service: str) -> DbCredentials:
        data = await self.read(f"wms/{env}/db/{service}")
        return DbCredentials(
            host=data["host"],
            port=int(data["port"]),
            database=data["database"],
            schema=data["schema"],
            owner_username=data["owner_username"],
            owner_password=data["owner_password"],
            app_username=data["app_username"],
            app_password=data["app_password"],
        )
