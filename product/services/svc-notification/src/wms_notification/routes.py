"""Notification API. Served under ``/api/notification/v1`` (prefix added by the app factory)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from wms_common.context import CurrentPrincipal

from . import __version__

router = APIRouter(tags=["notification"])


class InfoResponse(BaseModel):
    service: str
    version: str
    tenant_id: UUID


@router.get("/info", summary="Service identity and the caller's tenant (proves token verification works)")
async def get_info(principal: CurrentPrincipal) -> InfoResponse:
    return InfoResponse(service="notification", version=__version__, tenant_id=principal.tenant_id)
