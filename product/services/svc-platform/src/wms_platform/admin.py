"""Branding administration: read and edit the tenant's names, theme, defaults, logo and favicon.

Every change bumps ``version`` (sent as ``ETag``; ``If-Match`` is optional) and emits
``platform.branding_updated`` in the same transaction.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session, require_roles
from wms_common.errors import NotFound, ProblemError
from wms_common.objectstore import ObjectStoreError
from wms_common.outbox import enqueue_event
from wms_common.patching import IfMatch, check_version, provided, set_etag

from .assets import Assets, AssetStore, asset_url, object_key
from .branding import BrandingRecord, branding_for_tenant
from .images import MAX_UPLOAD_BYTES, AssetKind, ImageTooLarge, UnsupportedImage, process_image

logger = logging.getLogger(__name__)

router = APIRouter(tags=["platform"])

AdminOnly = Annotated[Principal, Depends(require_roles("tenant_admin", "platform_admin"))]


def _http_url(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("must be an http or https address")
    return value


def _time_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError("unknown time zone (use an IANA name such as Asia/Kolkata)") from None
    return value


def _upper(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
SupportUrl = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=500), AfterValidator(_http_url)
]
TimeZone = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64), AfterValidator(_time_zone)
]
Country = Annotated[str, BeforeValidator(_upper), StringConstraints(pattern=r"^[A-Z]{2}$")]
Currency = Annotated[str, BeforeValidator(_upper), StringConstraints(pattern=r"^[A-Z]{3}$")]


class BrandingResponse(BaseModel):
    tenant_code: str
    product_name: str
    company_name: str
    logo_url: str | None
    favicon_url: str | None
    support_url: str | None
    # fixed at provisioning: printed labels carry it
    qr_uri_scheme: str
    # the default theme's tokens (read-only here; see /themes)
    theme: dict[str, Any]
    default_theme_id: str
    default_locale: str
    default_timezone: str
    # ISO 3166 country: picks the tax regime for orders and invoices
    country: str
    # ISO 4217 currency the books are kept in
    base_currency: str
    updated_at: datetime
    version: int


class BrandingPatch(BaseModel):
    """Send only what changes; ``support_url`` may be ``null``. The theme is chosen in the theme library."""

    model_config = ConfigDict(extra="forbid")

    product_name: Name | None = None
    company_name: Name | None = None
    support_url: SupportUrl | None = None
    default_locale: Literal["en", "hi", "ar"] | None = None
    default_timezone: TimeZone | None = None
    country: Country | None = None
    base_currency: Currency | None = None


_TENANT_FIELDS = ("default_locale", "default_timezone", "country", "base_currency")


def _response(record: BrandingRecord, response: Response) -> BrandingResponse:
    set_etag(response, record.version)
    return BrandingResponse(
        tenant_code=record.tenant_code,
        product_name=record.product_name,
        company_name=record.company_name,
        logo_url=asset_url(record.logo_object_key),
        favicon_url=asset_url(record.favicon_object_key),
        support_url=record.support_url,
        qr_uri_scheme=record.qr_uri_scheme,
        theme=record.theme.to_json(),
        default_theme_id=record.default_theme_id,
        default_locale=record.default_locale,
        default_timezone=record.default_timezone,
        country=record.country,
        base_currency=record.base_currency,
        updated_at=record.updated_at,
        version=record.version,
    )


async def locked_branding(
    session: AsyncSession, principal: Principal, if_match: str | None
) -> BrandingRecord:
    record = await branding_for_tenant(session, principal.tenant_id, for_update=True)
    if record is None:
        raise NotFound("This tenant has not been provisioned yet", code="TENANT_NOT_PROVISIONED")
    check_version(if_match, record.version)
    return record


async def save_branding(
    session: AsyncSession,
    principal: Principal,
    record: BrandingRecord,
    branding: dict[str, Any],
    tenant: dict[str, Any],
    changed: list[str],
) -> BrandingRecord:
    """Write the changes, bump the version and emit the event; returns the fresh record."""
    params: dict[str, Any] = {"tenant_id": record.tenant_id, "actor": principal.user_id}
    sets = ["version = version + 1", "updated_at = now()", "updated_by = :actor"]
    # column names come from the patch model's fixed fields, never from request data
    for column, value in branding.items():
        sets.append(
            f"{column} = CAST(:{column} AS jsonb)" if column == "theme_json" else f"{column} = :{column}"
        )
        params[column] = value
    statement = f"UPDATE platform.tenant_branding SET {', '.join(sets)} WHERE tenant_id = :tenant_id"  # noqa: S608
    await session.execute(text(statement), params)
    if tenant:
        tenant_sets = ", ".join(f"{column} = :{column}" for column in tenant)
        statement = f"UPDATE platform.tenants SET {tenant_sets}, updated_at = now() WHERE id = :tenant_id"  # noqa: S608
        await session.execute(text(statement), {"tenant_id": record.tenant_id, **tenant})
    fresh = await branding_for_tenant(session, record.tenant_id)
    assert fresh is not None
    await enqueue_event(
        session,
        domain="platform",
        tenant_id=record.tenant_id,
        event_type="platform.branding_updated",
        aggregate_type="tenant_branding",
        aggregate_id=str(record.tenant_id),
        # The profile rides along so consumers (commerce) can keep a copy without calling back.
        payload={
            "tenant_code": record.tenant_code,
            "version": fresh.version,
            "changed": sorted(changed),
            "profile": {
                "company_name": fresh.company_name,
                "country": fresh.country,
                "base_currency": fresh.base_currency,
                "default_timezone": fresh.default_timezone,
            },
        },
        actor=principal.user_id,
    )
    return fresh


@router.get("/branding", summary="Full branding record of the caller's tenant (admin)")
async def get_branding(principal: AdminOnly, session: Session, response: Response) -> BrandingResponse:
    record = await branding_for_tenant(session, principal.tenant_id)
    if record is None:
        raise NotFound("This tenant has not been provisioned yet", code="TENANT_NOT_PROVISIONED")
    return _response(record, response)


@router.patch("/branding", summary="Change names, support address, theme, default language or time zone")
async def patch_branding(
    body: BrandingPatch,
    principal: AdminOnly,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> BrandingResponse:
    values = provided(body, nullable={"support_url"})
    record = await locked_branding(session, principal, if_match)
    if not values:
        return _response(record, response)

    branding: dict[str, Any] = {}
    tenant: dict[str, Any] = {}
    for name, value in values.items():
        if name in _TENANT_FIELDS:
            tenant[name] = value
        else:
            branding[name] = value
    fresh = await save_branding(session, principal, record, branding, tenant, list(values))
    return _response(fresh, response)


# --- logo and favicon ----------------------------------------------------------------------------

_KIND_COLUMN: dict[AssetKind, str] = {"logo": "logo_object_key", "favicon": "favicon_object_key"}


async def _read_body(request: Request) -> bytes:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if not content_type.startswith("image/"):
        raise UnsupportedImage("Send the image file itself as the request body with an image/* content type")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
        raise ImageTooLarge(extras={"max_bytes": MAX_UPLOAD_BYTES})
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_UPLOAD_BYTES:
            raise ImageTooLarge(extras={"max_bytes": MAX_UPLOAD_BYTES})
        chunks.append(chunk)
    return b"".join(chunks)


async def _delete_later(assets: AssetStore, key: str) -> None:
    try:
        await assets.store.delete(assets.bucket, key)
    except ObjectStoreError:
        # harmless: the object is no longer referenced; the asset sweeper removes it later
        logger.warning("could not delete unreferenced branding image %s", key)


def _storage_failed() -> ProblemError:
    return ProblemError(
        "The image could not be stored; try again later",
        status=503,
        code="OBJECT_STORE_UNAVAILABLE",
        title="Service unavailable",
    )


@router.put(
    "/branding/assets/{kind}",
    summary="Upload the logo or favicon (raw image body: PNG, JPEG or WebP; favicon also ICO; max 2 MiB)",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                media: {"schema": {"type": "string", "format": "binary"}}
                for media in ("image/png", "image/jpeg", "image/webp", "image/x-icon")
            },
        }
    },
)
async def put_asset(
    kind: AssetKind,
    request: Request,
    principal: AdminOnly,
    session: Session,
    assets: Assets,
    background: BackgroundTasks,
    response: Response,
    if_match: IfMatch = None,
) -> BrandingResponse:
    image = process_image(kind, await _read_body(request))
    record = await locked_branding(session, principal, if_match)
    key = object_key(record.tenant_id, kind, image.digest)
    previous = record.logo_object_key if kind == "logo" else record.favicon_object_key
    if previous == key:
        return _response(record, response)
    try:
        await assets.store.put(assets.bucket, key, image.data, image.content_type)
    except ObjectStoreError:
        raise _storage_failed() from None
    try:
        fresh = await save_branding(session, principal, record, {_KIND_COLUMN[kind]: key}, {}, [kind])
    except Exception:
        await _delete_later(assets, key)
        raise
    if previous:
        background.add_task(_delete_later, assets, previous)
    return _response(fresh, response)


@router.delete(
    "/branding/assets/{kind}", summary="Remove the logo or favicon (the product name is shown instead)"
)
async def delete_asset(
    kind: AssetKind,
    principal: AdminOnly,
    session: Session,
    assets: Assets,
    background: BackgroundTasks,
    response: Response,
    if_match: IfMatch = None,
) -> BrandingResponse:
    record = await locked_branding(session, principal, if_match)
    previous = record.logo_object_key if kind == "logo" else record.favicon_object_key
    if previous is None:
        return _response(record, response)
    fresh = await save_branding(session, principal, record, {_KIND_COLUMN[kind]: None}, {}, [kind])
    background.add_task(_delete_later, assets, previous)
    return _response(fresh, response)
