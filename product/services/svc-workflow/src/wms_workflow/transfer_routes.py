"""Transfer routes (P2-F04): which moves between stores are allowed, and with what controls.

A route selects a source and a destination by store kind, a specific store and/or a facility subtree
(empty = any). A transfer must match an enabled route; when several match, the strictest one applies
(an approval role first, tenant_admin before supervisor, then re-QC, then by code). ``allow_reverse`` makes
the route also cover the opposite direction. Every tenant starts with a few templates, created the first
time routes are used; admins edit, disable or add routes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request, Response
from pydantic import AfterValidator, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.context import Session
from wms_common.errors import Conflict, ProblemError
from wms_common.patching import IfMatch, check_version, set_etag

from .common import Admin, Body, Facility, Reader, Row, ShortText, Store, _upper, under

router = APIRouter(tags=["transfers"])
ApprovalRole = Literal["supervisor", "tenant_admin"]
RouteCode = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,39}$")]
KindCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
_SEEDED = "transfer_routes:templates"

# code, name, src kind, dst kind, approval role, allow_reverse
TEMPLATES: tuple[tuple[str, str, str | None, str | None, str | None, bool], ...] = (
    ("STORE-TO-PRODUCTION", "Storehouse to production store", "storehouse", "production_store", None, False),
    ("PRODUCTION-FLOOR", "Production store and floor", "production_store", "production_floor", None, True),
    ("STORE-TO-STORE", "Between storehouses", "storehouse", "storehouse", None, False),
    ("TO-ARCHIVE", "Into the archive", None, "archive", "supervisor", False),
    ("FROM-ARCHIVE", "Out of the archive", "archive", None, "supervisor", False),
)


class RouteIn(Body):
    code: RouteCode
    name: ShortText
    src_store_kind: KindCode | None = None
    src_store_id: UUID | None = None
    src_facility_id: UUID | None = None  # this facility and everything below it
    dst_store_kind: KindCode | None = None
    dst_store_id: UUID | None = None
    dst_facility_id: UUID | None = None
    requires_approval_role: ApprovalRole | None = None
    re_qc: bool = False  # received stock goes back to QC (for SKUs flagged re_qc_on_transfer)
    allow_reverse: bool = False
    enabled: bool = True


class RouteOut(RouteIn):
    id: UUID
    version: int
    created_by: str
    updated_by: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class End:
    facility: Facility
    store: Store


@dataclass(frozen=True)
class Match:
    route: Row
    reverse: bool


async def ensure_templates(session: AsyncSession, tenant_id: UUID, actor: str) -> None:
    """Create the template routes once per tenant (a marker row makes this safe under concurrency)."""
    created = (
        await session.execute(
            text(
                "INSERT INTO workflow.code_counters (tenant_id, name, value) VALUES (:t, :n, 1) "
                "ON CONFLICT (tenant_id, name) DO NOTHING RETURNING value"
            ),
            {"t": tenant_id, "n": _SEEDED},
        )
    ).scalar_one_or_none()
    if created is None:
        return
    for code, name, src, dst, role, reverse in TEMPLATES:
        await session.execute(
            text(
                "INSERT INTO workflow.transfer_routes (tenant_id, id, code, name, src_store_kind, "
                "dst_store_kind, requires_approval_role, allow_reverse, created_by, updated_by) "
                "VALUES (:t, :id, :c, :n, :src, :dst, :role, :rev, :a, :a) "
                "ON CONFLICT (tenant_id, code) DO NOTHING"
            ),
            {
                "t": tenant_id,
                "id": uuid4(),
                "c": code,
                "n": name,
                "src": src,
                "dst": dst,
                "role": role,
                "rev": reverse,
                "a": actor,
            },
        )


_ROLE_RANK = {"tenant_admin": 2, "supervisor": 1, None: 0}


def _selects(route: Row, side: str, end: End) -> bool:
    kind, store_id, path = route[f"{side}_store_kind"], route[f"{side}_store_id"], route[f"{side}_path"]
    if kind is not None and kind != end.store.kind_code:
        return False
    if store_id is not None and store_id != end.store.id:
        return False
    if route[f"{side}_facility_id"] is not None and (path is None or not under(end.facility.path, path)):
        return False
    return True


async def match(session: AsyncSession, tenant_id: UUID, actor: str, src: End, dst: End) -> Match:
    """The strictest enabled route covering src → dst; 409 ``NO_TRANSFER_ROUTE`` when there is none."""
    await ensure_templates(session, tenant_id, actor)
    rows = (
        await session.execute(
            text(
                "SELECT r.*, sf.path AS src_path, df.path AS dst_path FROM workflow.transfer_routes r "
                "LEFT JOIN workflow.facilities sf "
                "ON sf.tenant_id = r.tenant_id AND sf.id = r.src_facility_id "
                "LEFT JOIN workflow.facilities df "
                "ON df.tenant_id = r.tenant_id AND df.id = r.dst_facility_id "
                "WHERE r.tenant_id = :t AND r.enabled"
            ),
            {"t": tenant_id},
        )
    ).mappings()
    found: list[Match] = []
    for route in rows:
        if _selects(route, "src", src) and _selects(route, "dst", dst):
            found.append(Match(route, reverse=False))
        elif route["allow_reverse"] and _selects(route, "src", dst) and _selects(route, "dst", src):
            found.append(Match(route, reverse=True))
    if not found:
        raise Conflict(
            "No transfer route allows moving stock between these stores",
            code="NO_TRANSFER_ROUTE",
            extras={"from_store_kind": src.store.kind_code, "to_store_kind": dst.store.kind_code},
        )
    found.sort(
        key=lambda m: (-_ROLE_RANK[m.route["requires_approval_role"]], not m.route["re_qc"], m.route["code"])
    )
    return found[0]


# --- endpoints ---------------------------------------------------------------------------------------


def _out(row: Row) -> RouteOut:
    return RouteOut.model_validate({k: row[k] for k in RouteOut.model_fields})


async def _load(session: AsyncSession, tenant_id: UUID, route_id: UUID, *, lock: bool = False) -> Row:
    statement = "SELECT * FROM workflow.transfer_routes WHERE tenant_id = :t AND id = :i"
    if lock:
        statement += " FOR UPDATE"
    row = (await session.execute(text(statement), {"t": tenant_id, "i": route_id})).mappings().one_or_none()
    if row is None:
        raise ProblemError("Transfer route not found", status=404, code="TRANSFER_ROUTE_NOT_FOUND")
    return row


_COLUMNS = tuple(RouteIn.model_fields)


async def _code_free(session: AsyncSession, tenant_id: UUID, code: str, route_id: UUID | None) -> None:
    taken = (
        await session.execute(
            text("SELECT id FROM workflow.transfer_routes WHERE tenant_id = :t AND code = :c"),
            {"t": tenant_id, "c": code},
        )
    ).scalar_one_or_none()
    if taken is not None and taken != route_id:
        raise Conflict("A route with this code exists", code="DUPLICATE_CODE", extras={"code": code})


@router.get("/transfer-routes", summary="Transfer routes (templates are created on first use)")
async def list_routes(principal: Reader, session: Session, enabled: bool | None = None) -> list[RouteOut]:
    await ensure_templates(session, principal.tenant_id, principal.user_id)
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = "tenant_id = :t"
    if enabled is not None:
        where += " AND enabled = :e"
        params["e"] = enabled
    rows = await session.execute(
        text(f"SELECT * FROM workflow.transfer_routes WHERE {where} ORDER BY code"),  # noqa: S608
        params,
    )
    return [_out(r) for r in rows.mappings()]


@router.get("/transfer-routes/{route_id}", summary="A transfer route")
async def get_route(route_id: UUID, principal: Reader, session: Session, response: Response) -> RouteOut:
    out = _out(await _load(session, principal.tenant_id, route_id))
    set_etag(response, out.version)
    return out


@router.post("/transfer-routes", status_code=201, summary="Add a transfer route")
async def create_route(
    body: RouteIn, principal: Admin, session: Session, request: Request, response: Response
) -> RouteOut:
    await ensure_templates(session, principal.tenant_id, principal.user_id)
    await _code_free(session, principal.tenant_id, body.code, None)
    route_id = uuid4()
    values = body.model_dump()
    row = (
        (
            await session.execute(
                text(
                    f"INSERT INTO workflow.transfer_routes (tenant_id, id, {', '.join(_COLUMNS)}, "  # noqa: S608
                    f"created_by, updated_by) VALUES (:_t, :_id, {', '.join(':' + c for c in _COLUMNS)}, "
                    ":_a, :_a) RETURNING *"
                ),
                {**values, "_t": principal.tenant_id, "_id": route_id, "_a": principal.user_id},
            )
        )
        .mappings()
        .one()
    )
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{route_id}"
    set_etag(response, row["version"])
    return _out(row)


@router.put("/transfer-routes/{route_id}", summary="Replace a transfer route (open transfers keep theirs)")
async def replace_route(
    route_id: UUID,
    body: RouteIn,
    principal: Admin,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> RouteOut:
    current = await _load(session, principal.tenant_id, route_id, lock=True)
    check_version(if_match, current["version"])
    await _code_free(session, principal.tenant_id, body.code, route_id)
    sets = ", ".join(f"{c} = :{c}" for c in _COLUMNS)
    row = (
        (
            await session.execute(
                text(
                    f"UPDATE workflow.transfer_routes SET {sets}, version = version + 1, "  # noqa: S608
                    "updated_by = :_a, updated_at = now() WHERE tenant_id = :_t AND id = :_id RETURNING *"
                ),
                {**body.model_dump(), "_t": principal.tenant_id, "_id": route_id, "_a": principal.user_id},
            )
        )
        .mappings()
        .one()
    )
    set_etag(response, row["version"])
    return _out(row)
