"""Platform API. All paths are served under ``/api/platform/v1`` (prefix added by the app factory)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import text
from wms_common.auth import Principal
from wms_common.context import CurrentPrincipal, Session, require_roles
from wms_common.errors import NotFound

from .branding import (
    TENANT_CODE_RE,
    BrandingRecord,
    branding_for_tenant,
    normalize_host,
    resolve_public_branding,
)
from .locales import SUPPORTED_LOCALES, LocaleInfo

router = APIRouter(tags=["platform"])

ASSET_BASE = "/api/platform/v1/assets"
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
    created_at: datetime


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
                    "SELECT id, code, name, status, default_locale, default_timezone, created_at "
                    "FROM platform.tenants WHERE id = :tenant_id"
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


class BootstrapResponse(BaseModel):
    tenant_code: str
    default_locale: str
    locales: list[LocaleInfo]
    branding: PublicBranding
    # Changes whenever branding changes; clients use it to decide whether to refetch
    version: str


def _asset_url(kind: str, key: str | None) -> str | None:
    return f"{ASSET_BASE}/{kind}" if key else None


def _bootstrap_body(record: BrandingRecord) -> BootstrapResponse:
    return BootstrapResponse(
        tenant_code=record.tenant_code,
        default_locale=record.default_locale,
        locales=list(SUPPORTED_LOCALES),
        branding=PublicBranding(
            product_name=record.product_name,
            company_name=record.company_name,
            logo_url=_asset_url("logo", record.logo_object_key),
            favicon_url=_asset_url("favicon", record.favicon_object_key),
            support_url=record.support_url,
            theme=record.theme.to_json(),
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


# --- admin read ----------------------------------------------------------------------------------


class BrandingResponse(BaseModel):
    tenant_code: str
    product_name: str
    company_name: str
    logo_url: str | None
    favicon_url: str | None
    support_url: str | None
    qr_uri_scheme: str
    theme: dict[str, Any]
    default_locale: str
    default_timezone: str
    updated_at: datetime


AdminOnly = Annotated[Principal, Depends(require_roles("tenant_admin", "platform_admin"))]


@router.get("/branding", summary="Full branding record of the caller's tenant (admin)")
async def get_branding(principal: AdminOnly, session: Session) -> BrandingResponse:
    record = await branding_for_tenant(session, principal.tenant_id)
    if record is None:
        raise NotFound("This tenant has not been provisioned yet", code="TENANT_NOT_PROVISIONED")
    return BrandingResponse(
        tenant_code=record.tenant_code,
        product_name=record.product_name,
        company_name=record.company_name,
        logo_url=_asset_url("logo", record.logo_object_key),
        favicon_url=_asset_url("favicon", record.favicon_object_key),
        support_url=record.support_url,
        qr_uri_scheme=record.qr_uri_scheme,
        theme=record.theme.to_json(),
        default_locale=record.default_locale,
        default_timezone=record.default_timezone,
        updated_at=record.updated_at,
    )
