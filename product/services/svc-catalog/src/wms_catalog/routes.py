"""Catalog API. Served under ``/api/catalog/v1`` (prefix added by the app factory)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from wms_common.context import CurrentPrincipal

from . import __version__, customers, departments, facilities, resend, skus, stores, suppliers, uoms

router = APIRouter(tags=["catalog"])


class InfoResponse(BaseModel):
    service: str
    version: str
    tenant_id: UUID


@router.get("/info", summary="Service identity and the caller's tenant (proves token verification works)")
async def get_info(principal: CurrentPrincipal) -> InfoResponse:
    return InfoResponse(service="catalog", version=__version__, tenant_id=principal.tenant_id)


router.include_router(facilities.router)
router.include_router(stores.router)
router.include_router(departments.router)
router.include_router(uoms.router)
router.include_router(skus.router)
router.include_router(suppliers.router)
router.include_router(customers.router)
router.include_router(resend.router)
