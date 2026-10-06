"""Branding images: object keys, public URLs and the public asset route.

Objects are content-addressed (``tenants/<tenant>/<kind>-<hash>.png``) and the public URL names the same
file, so browsers and the gateway may cache an asset for a year: a new upload gets a new URL.
Object keys and bucket names never leave the service.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from wms_common.context import Session
from wms_common.errors import NotFound, ProblemError
from wms_common.objectstore import ObjectStore

from .branding import TENANT_CODE_RE, normalize_host, resolve_public_branding
from .images import AssetKind

ASSET_BASE = "/api/platform/v1/assets"
_FILE_RE = re.compile(r"^(logo|favicon)-[0-9a-f]{32}\.png$")
ONE_YEAR_S = 365 * 24 * 3600

router = APIRouter(tags=["platform"])


@dataclass(frozen=True)
class AssetStore:
    store: ObjectStore
    bucket: str


def get_assets(request: Request) -> AssetStore:
    assets: AssetStore | None = getattr(request.app.state, "assets", None)
    if assets is None:
        raise ProblemError(
            "File storage is not available",
            status=503,
            code="OBJECT_STORE_UNAVAILABLE",
            title="Service unavailable",
        )
    return assets


Assets = Annotated[AssetStore, Depends(get_assets)]


def object_key(tenant_id: UUID, kind: AssetKind, digest: str) -> str:
    return f"tenants/{tenant_id}/{kind}-{digest[:32]}.png"


def file_name(key: str) -> str:
    return key.rsplit("/", 1)[-1]


def asset_url(key: str | None) -> str | None:
    return f"{ASSET_BASE}/{file_name(key)}" if key else None


@router.get(
    "/assets/{name}",
    summary="Public logo or favicon of the host's tenant (immutable URL per upload)",
    responses={200: {"content": {"image/png": {}}}},
)
async def get_asset(
    request: Request,
    session: Session,
    name: Annotated[str, Path(pattern=_FILE_RE.pattern)],
    tenant: Annotated[str | None, Query(pattern=TENANT_CODE_RE.pattern)] = None,
) -> Response:
    host = normalize_host(request.headers.get("x-forwarded-host") or request.headers.get("host"))
    record = await resolve_public_branding(session, tenant_code=tenant, host=host)
    current = None
    if record is not None:
        key = record.logo_object_key if name.startswith("logo-") else record.favicon_object_key
        current = key if key and file_name(key) == name else None
    if current is None:
        raise NotFound("No such image", code="ASSET_NOT_FOUND")
    assets: AssetStore | None = getattr(request.app.state, "assets", None)
    stored = await assets.store.get(assets.bucket, current) if assets else None
    if stored is None:
        raise NotFound("No such image", code="ASSET_NOT_FOUND")
    return Response(
        content=stored.data,
        media_type="image/png",
        headers={
            "Cache-Control": f"public, max-age={ONE_YEAR_S}, immutable",
            "ETag": f'"{name.split("-", 1)[1].removesuffix(".png")}"',
            "Vary": "Host, X-Forwarded-Host",
            # opened directly, the image cannot run or load anything
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cross-Origin-Resource-Policy": "same-site",
        },
    )
