"""Per-tenant document number prefixes (tenant admins choose them; everyone may read them).

A document number is ``<prefix>-<6-digit sequence>``. The defaults name the stage the document belongs to:
RC goods receipt, QC quality inspection, IS stock issue (materials used), PR production (an issue that makes
a product), TR transfer, SC stock correction, DN dispatch (delivery note). Each kind keeps its own sequence
whatever its prefix, so the prefixes must differ from each other; a changed prefix applies to documents
created from then on.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.context import Session
from wms_common.errors import ProblemError
from wms_common.patching import IfMatch, check_version, set_etag

from .common import Admin, Body, Reader

router = APIRouter(tags=["settings"])

Kind = Literal["receipt", "inspection", "issue", "production", "transfer", "correction", "dispatch"]
DEFAULTS: dict[str, str] = {
    "receipt": "RC",
    "inspection": "QC",
    "issue": "IS",
    "production": "PR",
    "transfer": "TR",
    "correction": "SC",
    "dispatch": "DN",
}
COUNTERS: dict[str, str] = {
    "receipt": "receipts",
    "inspection": "inspections",
    "issue": "issues",
    "production": "production",
    "transfer": "transfers",
    "correction": "corrections",
    "dispatch": "dispatches",
}

Prefix = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]{0,5}$", description="1-6 capital letters or digits")]


class NumberingIn(Body):
    receipt: Prefix
    inspection: Prefix
    issue: Prefix
    production: Prefix
    transfer: Prefix
    correction: Prefix = DEFAULTS["correction"]  # optional for clients written before corrections
    dispatch: Prefix = DEFAULTS["dispatch"]


class NumberingOut(NumberingIn):
    version: int
    updated_by: str | None
    updated_at: datetime | None


async def _load(session: AsyncSession, tenant_id: UUID) -> NumberingOut:
    row = (
        (
            await session.execute(
                text("SELECT * FROM workflow.numbering WHERE tenant_id = :t"), {"t": tenant_id}
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return NumberingOut(**DEFAULTS, version=0, updated_by=None, updated_at=None)
    return NumberingOut(
        **{**DEFAULTS, **row["prefixes"]},
        version=row["version"],
        updated_by=row["updated_by"],
        updated_at=row["updated_at"],
    )


async def next_number(session: AsyncSession, tenant_id: UUID, kind: Kind) -> str:
    prefix = getattr(await _load(session, tenant_id), kind)
    value = (
        await session.execute(
            text(
                "INSERT INTO workflow.code_counters (tenant_id, name, value) VALUES (:t, :n, 1) "
                "ON CONFLICT (tenant_id, name) DO UPDATE SET value = workflow.code_counters.value + 1 "
                "RETURNING value"
            ),
            {"t": tenant_id, "n": COUNTERS[kind]},
        )
    ).scalar_one()
    return f"{prefix}-{int(value):06d}"


@router.get(
    "/numbering", summary="The tenant's document number prefixes (defaults until an admin saves them)"
)
async def get_numbering(principal: Reader, session: Session, response: Response) -> NumberingOut:
    current = await _load(session, principal.tenant_id)
    set_etag(response, current.version)
    return current


@router.put("/numbering", summary="Change the tenant's document number prefixes")
async def put_numbering(
    body: NumberingIn, principal: Admin, session: Session, response: Response, if_match: IfMatch = None
) -> NumberingOut:
    prefixes = body.model_dump()
    seen: dict[str, str] = {}
    for kind, prefix in prefixes.items():
        if prefix in seen:
            raise ProblemError(
                f"{kind} and {seen[prefix]} cannot share the prefix {prefix}",
                status=422,
                code="PREFIX_DUPLICATE",
                extras={"prefix": prefix, "fields": [seen[prefix], kind]},
            )
        seen[prefix] = kind
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('workflow.numbering:' || CAST(:t AS text)))"),
        {"t": principal.tenant_id},
    )
    check_version(if_match, (await _load(session, principal.tenant_id)).version)
    await session.execute(
        text(
            "INSERT INTO workflow.numbering (tenant_id, prefixes, updated_by) "
            "VALUES (:t, CAST(:p AS jsonb), :a) ON CONFLICT (tenant_id) DO UPDATE SET "
            "prefixes = EXCLUDED.prefixes, updated_by = EXCLUDED.updated_by, "
            "version = workflow.numbering.version + 1, updated_at = now()"
        ),
        {"t": principal.tenant_id, "p": json.dumps(prefixes), "a": principal.user_id},
    )
    current = await _load(session, principal.tenant_id)
    set_etag(response, current.version)
    return current
