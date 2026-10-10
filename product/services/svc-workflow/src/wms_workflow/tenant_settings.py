"""Per-tenant workflow controls (tenant admins edit them; everyone may read them).

Defaults are the safe choice: stock issues need a supervisor's approval, nobody approves their own
document, QC is decided by someone other than the person who posted the stock, and reservations are held
for 7 days before they are given back. Every kind of workflow e-mail is on.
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
    email_approvals: bool = True
    email_qc: bool = True
    email_outcomes: bool = True
    email_qc_failures: bool = True
    version: int = 0
    updated_by: str | None = None
    updated_at: datetime | None = None


class SettingsIn(Body):
    require_issue_approval: bool
    allow_self_approval: bool
    qc_by_other_user: bool
    reservation_hold_days: int = Field(ge=0, le=365, description="0 = reservations are held until used")
    email_approvals: bool = Field(default=True, description="E-mail approvers when a document waits for them")
    email_qc: bool = Field(default=True, description="E-mail inspectors when stock waits for QC")
    email_outcomes: bool = Field(default=True, description="E-mail authors when their document is decided")
    email_qc_failures: bool = Field(default=True, description="E-mail the receiver when QC rejects stock")


class SettingsOut(SettingsIn):
    version: int
    updated_by: str | None
    updated_at: datetime | None


_FIELDS = (
    "require_issue_approval",
    "allow_self_approval",
    "qc_by_other_user",
    "reservation_hold_days",
    "email_approvals",
    "email_qc",
    "email_outcomes",
    "email_qc_failures",
)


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
        **{name: row[name] for name in _FIELDS},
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
        **{name: getattr(s, name) for name in _FIELDS},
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
    columns = ", ".join(_FIELDS)
    values = ", ".join(f":{name}" for name in _FIELDS)
    updates = ", ".join(f"{name} = EXCLUDED.{name}" for name in _FIELDS)
    # column names come from _FIELDS, never from request data
    await session.execute(
        text(
            f"INSERT INTO workflow.settings (tenant_id, {columns}, updated_by) VALUES (:t, {values}, :a) "  # noqa: S608
            f"ON CONFLICT (tenant_id) DO UPDATE SET {updates}, updated_by = EXCLUDED.updated_by, "
            "version = workflow.settings.version + 1, updated_at = now()"
        ),
        {"t": principal.tenant_id, "a": principal.user_id, **body.model_dump(include=set(_FIELDS))},
    )
    current = await load(session, principal.tenant_id)
    set_etag(response, current.version)
    return _out(current)
