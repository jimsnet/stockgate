"""Per-tenant workflow controls (tenant admins edit them; everyone may read them).

Defaults are the safe choice: stock issues need a supervisor's approval, nobody approves their own
document, QC is decided by someone other than the person who posted the stock, and reservations are held
for 7 days before they are given back.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Forbidden
from wms_common.patching import IfMatch, check_version, set_etag

from .common import Admin, Body, Reader

router = APIRouter(tags=["settings"])


@dataclass(frozen=True)
class TenantSettings:
    require_issue_approval: bool = True
    allow_self_approval: bool = False
    qc_by_other_user: bool = True
    reservation_hold_days: int = 7
    version: int = 0
    updated_by: str | None = None
    updated_at: datetime | None = None


class SettingsIn(Body):
    require_issue_approval: bool
    allow_self_approval: bool
    qc_by_other_user: bool
    reservation_hold_days: int = Field(ge=0, le=365, description="0 = reservations are held until used")


class SettingsOut(SettingsIn):
    version: int
    updated_by: str | None
    updated_at: datetime | None


async def load(session: AsyncSession, tenant_id: UUID) -> TenantSettings:
    row = (
        (
            await session.execute(
                text("SELECT * FROM workflow.settings WHERE tenant_id = :t"), {"t": tenant_id}
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return TenantSettings()
    return TenantSettings(
        require_issue_approval=row["require_issue_approval"],
        allow_self_approval=row["allow_self_approval"],
        qc_by_other_user=row["qc_by_other_user"],
        reservation_hold_days=row["reservation_hold_days"],
        version=row["version"],
        updated_by=row["updated_by"],
        updated_at=row["updated_at"],
    )


async def require_not_own(session: AsyncSession, principal: Principal, row: object, what: str) -> None:
    """Refuse an approval of one's own document unless the tenant allows it."""
    created_by = row["created_by"]  # type: ignore[index]
    if created_by == principal.user_id and not (await load(session, principal.tenant_id)).allow_self_approval:
        raise Forbidden(f"You cannot approve your own {what}", code="SELF_APPROVAL")


def _out(s: TenantSettings) -> SettingsOut:
    return SettingsOut(
        require_issue_approval=s.require_issue_approval,
        allow_self_approval=s.allow_self_approval,
        qc_by_other_user=s.qc_by_other_user,
        reservation_hold_days=s.reservation_hold_days,
        version=s.version,
        updated_by=s.updated_by,
        updated_at=s.updated_at,
    )


@router.get("/settings", summary="The tenant's workflow controls (defaults until an admin saves them)")
async def get_settings(principal: Reader, session: Session, response: Response) -> SettingsOut:
    current = await load(session, principal.tenant_id)
    set_etag(response, current.version)
    return _out(current)


@router.put("/settings", summary="Change the tenant's workflow controls")
async def put_settings(
    body: SettingsIn, principal: Admin, session: Session, response: Response, if_match: IfMatch = None
) -> SettingsOut:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('workflow.settings:' || CAST(:t AS text)))"),
        {"t": principal.tenant_id},
    )
    check_version(if_match, (await load(session, principal.tenant_id)).version)
    await session.execute(
        text(
            "INSERT INTO workflow.settings (tenant_id, require_issue_approval, allow_self_approval, "
            "qc_by_other_user, reservation_hold_days, updated_by) VALUES (:t, :ria, :asa, :qc, :hold, :a) "
            "ON CONFLICT (tenant_id) DO UPDATE SET require_issue_approval = EXCLUDED.require_issue_approval, "
            "allow_self_approval = EXCLUDED.allow_self_approval, "
            "qc_by_other_user = EXCLUDED.qc_by_other_user, "
            "reservation_hold_days = EXCLUDED.reservation_hold_days, updated_by = EXCLUDED.updated_by, "
            "version = workflow.settings.version + 1, updated_at = now()"
        ),
        {
            "t": principal.tenant_id,
            "ria": body.require_issue_approval,
            "asa": body.allow_self_approval,
            "qc": body.qc_by_other_user,
            "hold": body.reservation_hold_days,
            "a": principal.user_id,
        },
    )
    current = await load(session, principal.tenant_id)
    set_etag(response, current.version)
    return _out(current)
