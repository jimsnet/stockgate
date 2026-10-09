"""Facilities: the physical hierarchy (site > warehouse > zone > rack > bin).

* A facility's ``path`` is the dotted list of codes from its root (``WH-01.A.R3``). Access scopes in tokens
  use these paths (``WH-01.*`` = that facility and everything below), so ``code`` never changes.
* Any node can hold stock. A child must be *deeper* than its parent (a rack cannot contain a zone), but
  levels may be skipped: a tenant with one warehouse and bins needs no zones or racks.
* Facilities are deactivated, never deleted (history keeps pointing at them).
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Query, Request, Response
from psycopg.types.json import Jsonb
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Conflict, Forbidden, NotFound, ProblemError

from .common import (
    Admin,
    IfMatch,
    Reader,
    Row,
    as_jsonb,
    check_version,
    count_and_rows,
    fetch_row,
    insert_row,
    like_pattern,
    new_id,
    plain_json,
    provided,
    set_created,
    set_etag,
    update_row,
)
from .events import emit
from .fields import IdsQuery, LimitQuery, OffsetQuery, Page, StatusQuery, TextQuery
from .models import FacilityCreate, FacilityNode, FacilityOut, FacilityPatch, FacilityType
from .stock_positions import require_facility_empty

router = APIRouter(prefix="/facilities", tags=["facilities"])

RANK: dict[str, int] = {"site": 0, "warehouse": 1, "zone": 2, "rack": 3, "bin": 4}
_TAKEN = "FACILITY_CODE_TAKEN"


# --- helpers ---------------------------------------------------------------------------------------


def scope_condition(principal: Principal, column: str = "path") -> tuple[str, dict[str, str]]:
    """SQL predicate (and parameters) restricting ``column`` to the caller's facility scopes."""
    scopes = principal.scopes
    if scopes.unrestricted:
        return "TRUE", {}
    if not scopes:
        return "FALSE", {}
    parts: list[str] = []
    params: dict[str, str] = {}
    for index, pattern in enumerate(scopes.patterns):
        if pattern.endswith(".*"):
            base = pattern[:-2]
            params[f"scope{index}"] = base
            params[f"scope{index}_below"] = like_pattern(base)[1:-1] + ".%"
            parts.append(f"({column} = :scope{index} OR {column} LIKE :scope{index}_below ESCAPE '\\')")
        else:
            params[f"scope{index}"] = pattern
            parts.append(f"{column} = :scope{index}")
    return "(" + " OR ".join(parts) + ")", params


def require_timezone(name: str | None) -> None:
    if name is None:
        return
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ProblemError(
            "Unknown time zone (use an IANA name such as Asia/Kolkata)",
            status=422,
            code="INVALID_TIMEZONE",
            extras={"timezone": name},
        ) from exc


def require_root_scope(principal: Principal) -> None:
    if not principal.scopes.unrestricted:
        raise Forbidden(
            "Creating or moving a top-level facility needs access to all facilities",
            code="FACILITY_OUT_OF_SCOPE",
        )


async def lock_tree(session: AsyncSession, principal: Principal) -> None:
    """Serialise structural changes (create, move, activate) per tenant so paths cannot race."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"catalog.facilities:{principal.tenant_id}"},
    )


async def _parent(session: AsyncSession, principal: Principal, parent_id: UUID) -> Row:
    row = await fetch_row(session, "facilities", principal.tenant_id, parent_id)
    if row is None:
        raise ProblemError("Parent facility not found", status=422, code="PARENT_NOT_FOUND")
    principal.require_facility(row["path"])
    return row


def _check_levels(child_type: str, parent: Row | None) -> None:
    if parent is not None and RANK[child_type] <= RANK[parent["type"]]:
        raise ProblemError(
            f"A {child_type} cannot be placed inside a {parent['type']}",
            status=422,
            code="INVALID_PARENT_TYPE",
            extras={"type": child_type, "parent_type": parent["type"]},
        )


def _out(row: Row) -> FacilityOut:
    return FacilityOut.model_validate(dict(row))


# --- reads -----------------------------------------------------------------------------------------


@router.get("", summary="List facilities you have access to")
async def list_facilities(
    principal: Reader,
    session: Session,
    q: TextQuery = None,
    status: StatusQuery = None,
    type: Annotated[FacilityType | None, Query()] = None,  # noqa: A002 - the API's field name
    parent_id: UUID | None = None,
    ids: IdsQuery = None,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> Page[FacilityOut]:
    scope_sql, scope_params = scope_condition(principal)
    where = ["tenant_id = :tenant", scope_sql]
    params: dict[str, Any] = {"tenant": principal.tenant_id, **scope_params}
    if ids:
        where.append("id = ANY(:ids)")
        params["ids"] = ids
    if q:
        where.append("(code ILIKE :q ESCAPE '\\' OR name ILIKE :q ESCAPE '\\')")
        params["q"] = like_pattern(q)
    if status:
        where.append("status = :status")
        params["status"] = status
    if type:
        where.append("type = :type")
        params["type"] = type
    if parent_id:
        where.append("parent_id = :parent")
        params["parent"] = parent_id
    total, rows = await count_and_rows(
        session,
        "SELECT * FROM catalog.facilities",
        " AND ".join(where),
        params,
        order_sql="path",
        limit=limit,
        offset=offset,
    )
    return Page[FacilityOut](items=[_out(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/tree", summary="Facility hierarchy (only the part you have access to)")
async def facility_tree(
    principal: Reader, session: Session, status: StatusQuery = None
) -> list[FacilityNode]:
    scope_sql, scope_params = scope_condition(principal)
    where = ["tenant_id = :tenant", scope_sql]
    params: dict[str, Any] = {"tenant": principal.tenant_id, **scope_params}
    if status:
        where.append("status = :status")
        params["status"] = status
    rows = (
        await session.execute(
            text(f"SELECT * FROM catalog.facilities WHERE {' AND '.join(where)} ORDER BY path"),  # noqa: S608
            params,
        )
    ).mappings()
    nodes = {r["id"]: FacilityNode.model_validate(dict(r)) for r in rows}
    roots: list[FacilityNode] = []
    for node in nodes.values():
        # A node whose parent is outside the caller's scope (or filtered out) is shown as a root
        parent = nodes.get(node.parent_id) if node.parent_id else None
        (parent.children if parent is not None else roots).append(node)
    return roots


@router.get("/{facility_id}", summary="Get a facility")
async def get_facility(
    facility_id: UUID, principal: Reader, session: Session, response: Response
) -> FacilityOut:
    row = await fetch_row(session, "facilities", principal.tenant_id, facility_id)
    if row is None:
        raise NotFound("Facility not found", code="FACILITY_NOT_FOUND")
    principal.require_facility(row["path"])
    out = _out(row)
    set_etag(response, out.version)
    return out


# --- writes ----------------------------------------------------------------------------------------


@router.post("", status_code=201, summary="Create a facility")
async def create_facility(
    body: FacilityCreate, principal: Admin, session: Session, request: Request, response: Response
) -> FacilityOut:
    require_timezone(body.timezone)
    await lock_tree(session, principal)
    parent: Row | None = None
    if body.parent_id is not None:
        parent = await _parent(session, principal, body.parent_id)
        if parent["status"] != "active":
            raise Conflict("The parent facility is inactive", code="PARENT_INACTIVE")
    else:
        require_root_scope(principal)
    _check_levels(body.type, parent)

    path = f"{parent['path']}.{body.code}" if parent is not None else body.code
    row = await insert_row(
        session,
        "facilities",
        {
            "id": new_id(),
            "tenant_id": principal.tenant_id,
            "code": body.code,
            "name": body.name,
            "type": body.type,
            "parent_id": body.parent_id,
            "path": path,
            "timezone": body.timezone,
            "tax_id": body.tax_id,
            "address": Jsonb(body.address.model_dump(mode="json")) if body.address else None,
        },
        actor=principal.user_id,
        taken_code=_TAKEN,
    )
    out = _out(row)
    await emit(
        session,
        tenant_id=principal.tenant_id,
        actor=principal.user_id,
        aggregate="facility",
        verb="created",
        snapshot=out,
    )
    set_created(request, response, out.id, out.version)
    return out


@router.patch("/{facility_id}", summary="Rename, retype, move, set time zone, or (de)activate")
async def patch_facility(
    facility_id: UUID,
    body: FacilityPatch,
    principal: Admin,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> FacilityOut:
    tenant = principal.tenant_id
    values = provided(body, nullable={"parent_id", "timezone", "tax_id", "address"})
    plain_json(values, ("address",))
    require_timezone(values.get("timezone"))
    if {"parent_id", "type", "status"} & values.keys():
        await lock_tree(session, principal)

    current = await fetch_row(session, "facilities", tenant, facility_id, lock=True)
    if current is None:
        raise NotFound("Facility not found", code="FACILITY_NOT_FOUND")
    principal.require_facility(current["path"])
    check_version(if_match, current["version"])

    new_type = str(values.get("type", current["type"]))
    new_status = values.get("status", current["status"])
    moving = "parent_id" in values and values["parent_id"] != current["parent_id"]
    parent: Row | None = None
    if "parent_id" in values and values["parent_id"] is not None:
        parent = await _parent(session, principal, values["parent_id"])
    elif "parent_id" not in values and current["parent_id"] is not None:
        parent = await fetch_row(session, "facilities", tenant, current["parent_id"])

    if moving:
        if parent is None:
            require_root_scope(principal)
        elif parent["path"] == current["path"] or parent["path"].startswith(current["path"] + "."):
            raise Conflict(
                "A facility cannot be moved into itself or its own descendants", code="FACILITY_CYCLE"
            )
    if moving or "type" in values:
        _check_levels(new_type, parent)
    if "type" in values and values["type"] != current["type"]:
        children = await session.execute(
            text("SELECT DISTINCT type FROM catalog.facilities WHERE tenant_id = :t AND parent_id = :p"),
            {"t": tenant, "p": facility_id},
        )
        if any(RANK[child] <= RANK[new_type] for (child,) in children):
            raise ProblemError(
                "Its sub-facilities must stay deeper than this facility",
                status=422,
                code="INVALID_FACILITY_TYPE",
            )
    if new_status == "active" and parent is not None and parent["status"] != "active":
        raise Conflict("The parent facility is inactive", code="PARENT_INACTIVE")
    if new_status == "inactive" and current["status"] == "active":
        active_children = await session.execute(
            text(
                "SELECT count(*) FROM catalog.facilities "
                "WHERE tenant_id = :t AND parent_id = :p AND status = 'active'"
            ),
            {"t": tenant, "p": facility_id},
        )
        if active_children.scalar_one():
            raise Conflict("Deactivate the sub-facilities first", code="FACILITY_HAS_ACTIVE_CHILDREN")
        await require_facility_empty(session, tenant, current["path"])

    changes = {k: v for k, v in values.items() if current[k] != v}
    new_path = current["path"]
    if moving:
        new_path = f"{parent['path']}.{current['code']}" if parent is not None else str(current["code"])
        changes["path"] = new_path
    if not changes:
        out = _out(current)
        set_etag(response, out.version)
        return out

    updated = await update_row(
        session,
        "facilities",
        tenant,
        facility_id,
        as_jsonb(changes, ("address",)),
        actor=principal.user_id,
        taken_code=_TAKEN,
    )
    out = _out(updated)
    await emit(
        session,
        tenant_id=tenant,
        actor=principal.user_id,
        aggregate="facility",
        verb="updated",
        snapshot=out,
        changed=list(changes),
    )
    if moving:
        await _repath_descendants(session, principal, current["path"], new_path)
    set_etag(response, out.version)
    return out


async def _repath_descendants(session: AsyncSession, principal: Principal, old: str, new: str) -> None:
    """Rewrite the paths below a moved facility and announce each (consumers use paths for scoping)."""
    rows = (
        await session.execute(
            text(
                "UPDATE catalog.facilities SET path = :new || substr(path, :cut), version = version + 1, "
                "updated_at = now(), updated_by = :actor "
                "WHERE tenant_id = :t AND path LIKE :below ESCAPE '\\' RETURNING *"
            ),
            {
                "new": new,
                "cut": len(old) + 1,
                "actor": principal.user_id,
                "t": principal.tenant_id,
                "below": like_pattern(old)[1:-1] + ".%",
            },
        )
    ).mappings()
    for row in rows.all():
        await emit(
            session,
            tenant_id=principal.tenant_id,
            actor=principal.user_id,
            aggregate="facility",
            verb="updated",
            snapshot=_out(row),
            changed=["path"],
        )
