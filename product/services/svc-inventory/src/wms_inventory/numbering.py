"""Per-tenant formats of the stock codes inventory creates (admins choose them; everyone may read them).

* pack: ``<pack>-<6-digit sequence>``, e.g. ``PK-000002``;
* expiry group inside a pack: ``<pack code>-<group><n>``, e.g. ``PK-000002-G1`` (the first expiry in pack 2);
* unit inside a pack: ``<pack code>-<unit><n>``, e.g. ``PK-000002-U3`` (unit 3 of pack 2);
* lot without a supplier lot code: ``<lot>-<yyyymmdd>-<sequence of the day>``, e.g. ``LT-20261007-001``.

Codes already printed keep their format; a change applies to codes created from then on. The pack and lot
prefixes must differ, and so must the group and unit markers, so a code always says what it is.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Annotated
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

DEFAULTS: dict[str, str] = {"pack": "PK", "group": "G", "unit": "U", "lot": "LT"}

Prefix = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]{0,5}$", description="1-6 capital letters or digits")]
Marker = Annotated[str, Field(pattern=r"^[A-Z]{1,3}$", description="1-3 capital letters")]


class NumberingIn(Body):
    pack: Prefix
    group: Marker
    unit: Marker
    lot: Prefix


class NumberingOut(NumberingIn):
    version: int
    updated_by: str | None
    updated_at: datetime | None

    def pack_code(self, number: int) -> str:
        return f"{self.pack}-{number:06d}"

    def group_code(self, pack_code: str, n: int) -> str:
        return f"{pack_code}-{self.group}{n}"

    def unit_code(self, pack_code: str, n: int) -> str:
        return f"{pack_code}-{self.unit}{n}"

    def lot_code(self, day: date, n: int) -> str:
        return f"{self.lot}-{day:%Y%m%d}-{n:03d}"


async def load(session: AsyncSession, tenant_id: UUID) -> NumberingOut:
    row = (
        (
            await session.execute(
                text("SELECT * FROM inventory.numbering WHERE tenant_id = :t"), {"t": tenant_id}
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return NumberingOut(**DEFAULTS, version=0, updated_by=None, updated_at=None)
    return NumberingOut(
        **{**DEFAULTS, **row["formats"]},
        version=row["version"],
        updated_by=row["updated_by"],
        updated_at=row["updated_at"],
    )


@router.get("/numbering", summary="How the tenant's pack, group, unit and lot codes are formed")
async def get_numbering(principal: Reader, session: Session, response: Response) -> NumberingOut:
    current = await load(session, principal.tenant_id)
    set_etag(response, current.version)
    return current


@router.put("/numbering", summary="Change how new pack, group, unit and lot codes are formed")
async def put_numbering(
    body: NumberingIn, principal: Admin, session: Session, response: Response, if_match: IfMatch = None
) -> NumberingOut:
    for first, second in (("pack", "lot"), ("group", "unit")):
        if getattr(body, first) == getattr(body, second):
            raise ProblemError(
                f"{first} and {second} cannot be the same",
                status=422,
                code="PREFIX_DUPLICATE",
                extras={"prefix": getattr(body, first), "fields": [first, second]},
            )
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('inventory.numbering:' || CAST(:t AS text)))"),
        {"t": principal.tenant_id},
    )
    check_version(if_match, (await load(session, principal.tenant_id)).version)
    await session.execute(
        text(
            "INSERT INTO inventory.numbering (tenant_id, formats, updated_by) "
            "VALUES (:t, CAST(:f AS jsonb), :a) ON CONFLICT (tenant_id) DO UPDATE SET "
            "formats = EXCLUDED.formats, updated_by = EXCLUDED.updated_by, "
            "version = inventory.numbering.version + 1, updated_at = now()"
        ),
        {"t": principal.tenant_id, "f": json.dumps(body.model_dump()), "a": principal.user_id},
    )
    current = await load(session, principal.tenant_id)
    set_etag(response, current.version)
    return current
