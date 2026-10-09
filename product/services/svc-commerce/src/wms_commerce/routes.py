"""Commerce API. Served under ``/api/commerce/v1`` (prefix added by the app factory)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text
from wms_common.context import CurrentPrincipal, Session

from . import __version__
from .common import Reader

router = APIRouter(tags=["commerce"])


class InfoResponse(BaseModel):
    service: str
    version: str
    tenant_id: UUID


@router.get("/info", summary="Service identity and the caller's tenant (proves token verification works)")
async def get_info(principal: CurrentPrincipal) -> InfoResponse:
    return InfoResponse(service="commerce", version=__version__, tenant_id=principal.tenant_id)


@router.get(
    "/people", summary="Names of users by id, for the ids documents record (unknown ids are left out)"
)
async def people(
    principal: Reader,
    session: Session,
    ids: Annotated[list[str], Query(alias="id", min_length=1, max_length=200)],
) -> dict[str, str]:
    rows = await session.execute(
        text("SELECT user_id, name FROM commerce.people WHERE tenant_id = :t AND user_id = ANY(:ids)"),
        {"t": principal.tenant_id, "ids": list(set(ids))},
    )
    return {row.user_id: row.name for row in rows}
