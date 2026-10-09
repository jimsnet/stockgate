"""Platform API. All paths are served under ``/api/platform/v1`` (prefix added by the app factory)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import text
from wms_common.context import CurrentPrincipal, Session
from wms_common.errors import NotFound

from .assets import asset_url
from .branding import TENANT_CODE_RE, BrandingRecord, normalize_host, resolve_public_branding
from .locales import SUPPORTED_LOCALES, LocaleInfo

router = APIRouter(tags=["platform"])

BOOTSTRAP_MAX_AGE_S = 60


# --- identity ------------------------------------------------------------------------------------


class MeResponse(BaseModel):
    user_id: str
    username: str | None
    tenant_id: UUID
    roles: list[str]
    facility_scopes: list[str]


class TenantResponse(BaseModel):
    id: UUID
    code: str
    name: str
    status: str
    default_locale: str
    default_timezone: str
    country: str
    base_currency: str
    created_at: datetime
    # Prefix of the QR payloads printed on labels (fixed at provisioning); signed-in users only.
    qr_uri_scheme: str | None


@router.get("/me", summary="Profile of the signed-in user (from the verified token)")
async def get_me(principal: CurrentPrincipal) -> MeResponse:
    return MeResponse(
        user_id=principal.user_id,
        username=principal.username,
        tenant_id=principal.tenant_id,
        roles=sorted(principal.roles),
        facility_scopes=list(principal.scopes.patterns),
    )


@router.get("/tenants/me", summary="Profile of the caller's tenant")
async def get_my_tenant(principal: CurrentPrincipal, session: Session) -> TenantResponse:
    row = (
        (
            await session.execute(
                text(
                    "SELECT t.id, t.code, t.name, t.status, t.default_locale, t.default_timezone, "
                    "t.country, t.base_currency, t.created_at, b.qr_uri_scheme FROM platform.tenants t "
                    "LEFT JOIN platform.tenant_branding b ON b.tenant_id = t.id WHERE t.id = :tenant_id"
                ),
                {"tenant_id": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFound("This tenant has not been provisioned yet", code="TENANT_NOT_PROVISIONED")
    return TenantResponse(**row)


# --- public bootstrap ----------------------------------------------------------------------------


class PublicBranding(BaseModel):
    product_name: str
    company_name: str
    logo_url: str | None
    favicon_url: str | None
    support_url: str | None
    theme: dict[str, Any]
    # which library theme ``theme`` is (users may pick another one in the app)
    default_theme_id: str


class BootstrapResponse(BaseModel):
    tenant_code: str
    default_locale: str
    # IANA zone used to show dates and times
    default_timezone: str
    locales: list[LocaleInfo]
    branding: PublicBranding
    # Changes whenever branding changes; clients use it to decide whether to refetch
    version: str


def _bootstrap_body(record: BrandingRecord) -> BootstrapResponse:
    return BootstrapResponse(
        tenant_code=record.tenant_code,
        default_locale=record.default_locale,
        default_timezone=record.default_timezone,
        locales=list(SUPPORTED_LOCALES),
        branding=PublicBranding(
            product_name=record.product_name,
            company_name=record.company_name,
            logo_url=asset_url(record.logo_object_key),
            favicon_url=asset_url(record.favicon_object_key),
            support_url=record.support_url,
            theme=record.theme.to_json(),
            default_theme_id=record.default_theme_id,
        ),
        version=record.updated_at.isoformat(),
    )


@router.get(
    "/bootstrap",
    summary="Public branding, theme and locales for the host the browser used",
    response_model=BootstrapResponse,
)
async def get_bootstrap(
    request: Request,
    session: Session,
    tenant: Annotated[
        str | None,
        Query(pattern=TENANT_CODE_RE.pattern, description="Tenant code; optional, normally resolved by host"),
    ] = None,
) -> Response:
    host = normalize_host(request.headers.get("x-forwarded-host") or request.headers.get("host"))
    record = await resolve_public_branding(session, tenant_code=tenant, host=host)
    if record is None:
        raise NotFound("No tenant is configured for this address", code="TENANT_NOT_FOUND")

    body = _bootstrap_body(record).model_dump_json().encode()
    etag = f'W/"{hashlib.sha256(body).hexdigest()[:32]}"'
    headers = {
        "ETag": etag,
        "Cache-Control": f"public, max-age={BOOTSTRAP_MAX_AGE_S}",
        # the answer depends on which host asked
        "Vary": "Host, X-Forwarded-Host",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)
