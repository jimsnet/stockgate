"""Platform API. All paths are served under ``/api/platform/v1`` (prefix added by the app factory)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from wms_common.context import CurrentPrincipal, Session
from wms_common.errors import NotFound

router = APIRouter(tags=["platform"])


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
