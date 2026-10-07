"""Recipes: which materials, in what quantities and with how much wastage, make a product.

A recipe makes ``output_quantity`` of a semi-finished or finished product. Each line names a material, the
quantity that goes into the product and the quantity expected to be wasted on top; both are issued and
consumed. A product has at most one active recipe, and only an active recipe raises issues: deactivating
it switches recipe-based issues for that product off (drafts already raised keep their lines).

``requirements`` scales the active recipe to the quantity to make; each quantity is rounded up to what the
material's unit allows, so enough is always issued.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.context import Session
from wms_common.errors import Conflict, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql
from wms_common.patching import IfMatch, check_version, set_etag

from .common import (
    Approver,
    Body,
    Catalog,
    LimitQuery,
    LongText,
    NonNegative,
    OffsetQuery,
    Page,
    Qty,
    Quantity,
    Reader,
    Row,
    ShortText,
    Sku,
    _upper,
    check_precision,
    like_pattern,
)

router = APIRouter(tags=["recipes"])
RecipeCode = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_.-]{0,39}$")]
RecipeStatus = Literal["active", "inactive"]
MADE = ("semi_finished", "finished")
_LARGEST = Decimal("999999999999")  # numeric(18, 6) holds 12 digits before the point


class RecipeLineIn(Body):
    sku_id: UUID
    quantity: Quantity
    wastage_quantity: NonNegative = Decimal(0)


class RecipeIn(Body):
    code: RecipeCode
    name: ShortText
    output_sku_id: UUID
    output_quantity: Quantity  # how much one batch of the recipe makes
    notes: LongText | None = None
    status: RecipeStatus = "active"
    lines: list[RecipeLineIn] = Field(min_length=1, max_length=200)


class StatusIn(Body):
    status: RecipeStatus


class RecipeLineOut(BaseModel):
    line_no: int
    sku_id: UUID
    sku_code: str
    sku_name: str
    base_uom_code: str
    quantity: Qty
    wastage_quantity: Qty


class RecipeSummary(BaseModel):
    id: UUID
    code: str
    name: str
    output_sku_id: UUID
    output_sku_code: str
    output_sku_name: str
    output_uom_code: str
    output_quantity: Qty
    status: RecipeStatus
    line_count: int
    version: int
    created_by: str
    updated_by: str
    created_at: datetime
    updated_at: datetime


class RecipeOut(RecipeSummary):
    notes: str | None
    lines: list[RecipeLineOut]


class RequirementOut(BaseModel):
    sku_id: UUID
    sku_code: str
    base_uom_code: str
    quantity: Qty  # what goes into the product
    wastage_quantity: Qty
    total_quantity: Qty  # what is issued: quantity + wastage


class RequirementsOut(BaseModel):
    recipe_id: UUID
    recipe_code: str
    output_sku_id: UUID
    output_sku_code: str
    quantity: Qty  # of the product to make
    lines: list[RequirementOut]


@dataclass(frozen=True)
class Requirement:
    sku_id: UUID
    sku_code: str
    base_uom_code: str
    quantity: Decimal
    wastage_quantity: Decimal

    @property
    def total(self) -> Decimal:
        return self.quantity + self.wastage_quantity


# --- reading -----------------------------------------------------------------------------------------

_SUMMARY_SQL = (
    "SELECT r.*, coalesce(s.sku_code, '?') AS output_sku_code, coalesce(s.name, '?') AS output_sku_name, "
    "coalesce(s.base_uom_code, '?') AS output_uom_code, (SELECT count(*) FROM workflow.recipe_lines l "
    "WHERE l.tenant_id = r.tenant_id AND l.recipe_id = r.id) AS line_count FROM workflow.recipes r "
    "LEFT JOIN workflow.skus s ON s.tenant_id = r.tenant_id AND s.id = r.output_sku_id"
)


def _summary(row: Row) -> dict[str, Any]:
    return {k: row[k] for k in RecipeSummary.model_fields}


async def _load(session: AsyncSession, tenant_id: UUID, recipe_id: UUID, *, lock: bool = False) -> Row:
    if lock:
        await session.execute(
            text("SELECT id FROM workflow.recipes WHERE tenant_id = :t AND id = :i FOR UPDATE"),
            {"t": tenant_id, "i": recipe_id},
        )
    row = (
        (
            await session.execute(
                text(f"{_SUMMARY_SQL} WHERE r.tenant_id = :t AND r.id = :i"),  # noqa: S608
                {"t": tenant_id, "i": recipe_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ProblemError("Recipe not found", status=404, code="RECIPE_NOT_FOUND")
    return row


async def _lines(session: AsyncSession, row: Row) -> list[Row]:
    result = await session.execute(
        text(
            "SELECT l.*, coalesce(s.sku_code, '?') AS sku_code, coalesce(s.name, '?') AS sku_name, "
            "coalesce(s.base_uom_code, '?') AS base_uom_code FROM workflow.recipe_lines l "
            "LEFT JOIN workflow.skus s ON s.tenant_id = l.tenant_id AND s.id = l.sku_id "
            "WHERE l.tenant_id = :t AND l.recipe_id = :r ORDER BY l.line_no"
        ),
        {"t": row["tenant_id"], "r": row["id"]},
    )
    return list(result.mappings().all())


async def _out(session: AsyncSession, row: Row) -> RecipeOut:
    lines = await _lines(session, row)
    return RecipeOut(
        **_summary(row),
        notes=row["notes"],
        lines=[RecipeLineOut.model_validate(dict(line)) for line in lines],
    )


async def active_for(session: AsyncSession, tenant_id: UUID, sku_id: UUID) -> Row:
    """The product's active recipe; 409 ``NO_ACTIVE_RECIPE`` when it has none."""
    row = (
        (
            await session.execute(
                text(
                    f"{_SUMMARY_SQL} WHERE r.tenant_id = :t AND r.output_sku_id = :s AND r.status = 'active'"
                ),  # noqa: S608
                {"t": tenant_id, "s": sku_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise Conflict(
            "This product has no active recipe", code="NO_ACTIVE_RECIPE", extras={"sku_id": str(sku_id)}
        )
    return row


def _round_up(value: Decimal, sku: Sku) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-sku.places), rounding=ROUND_CEILING)


async def requirements(
    session: AsyncSession, catalog: Catalog, recipe: Row, quantity: Decimal
) -> list[Requirement]:
    """What making ``quantity`` of the recipe's product takes, per material (rounded up to its unit)."""
    check_precision(await catalog.sku(recipe["output_sku_id"]), quantity, "produce.quantity")
    factor = quantity / Decimal(recipe["output_quantity"])
    needs: list[Requirement] = []
    for line in await _lines(session, recipe):
        sku = await catalog.sku(line["sku_id"])
        need = Requirement(
            sku_id=line["sku_id"],
            sku_code=line["sku_code"],
            base_uom_code=line["base_uom_code"],
            quantity=_round_up(Decimal(line["quantity"]) * factor, sku),
            wastage_quantity=_round_up(Decimal(line["wastage_quantity"]) * factor, sku),
        )
        if need.total > _LARGEST:
            raise ProblemError(
                "That is more than a document can hold", status=422, code="QUANTITY_TOO_LARGE",
                extras={"sku_id": str(sku.id)},
            )  # fmt: skip
        needs.append(need)
    return needs


# --- writing -----------------------------------------------------------------------------------------


async def _check(session: AsyncSession, tenant_id: UUID, body: RecipeIn, recipe_id: UUID | None) -> None:
    catalog = Catalog(session, tenant_id)
    output = await catalog.sku(body.output_sku_id)
    if output.item_type not in MADE:
        raise ProblemError(
            "A recipe makes a semi-finished or finished product",
            status=422,
            code="OUTPUT_NOT_PRODUCED",
            extras={"sku_code": output.sku_code, "item_type": output.item_type},
        )
    check_precision(output, body.output_quantity, "output_quantity")
    seen: set[UUID] = set()
    for n, line in enumerate(body.lines, start=1):
        if line.sku_id == body.output_sku_id:
            raise ProblemError(
                "A product cannot be made from itself", status=422, code="OUTPUT_IN_LINES", extras={"line": n}
            )
        if line.sku_id in seen:
            raise ProblemError(
                "Each material may appear once per recipe", status=422, code="DUPLICATE_SKU",
                extras={"line": n},
            )  # fmt: skip
        seen.add(line.sku_id)
        sku = await catalog.sku(line.sku_id)
        check_precision(sku, line.quantity, f"lines[{n}].quantity")
        check_precision(sku, line.wastage_quantity, f"lines[{n}].wastage_quantity")
    taken = (
        await session.execute(
            text("SELECT id FROM workflow.recipes WHERE tenant_id = :t AND code = :c"),
            {"t": tenant_id, "c": body.code},
        )
    ).scalar_one_or_none()
    if taken is not None and taken != recipe_id:
        raise Conflict("A recipe with this code exists", code="DUPLICATE_CODE", extras={"code": body.code})
    if body.status == "active":
        await _only_active(session, tenant_id, body.output_sku_id, recipe_id)


async def _only_active(session: AsyncSession, tenant_id: UUID, sku_id: UUID, recipe_id: UUID | None) -> None:
    other = (
        await session.execute(
            text(
                "SELECT code FROM workflow.recipes WHERE tenant_id = :t AND output_sku_id = :s "
                "AND status = 'active' AND id IS DISTINCT FROM :i"
            ),
            {"t": tenant_id, "s": sku_id, "i": recipe_id},
        )
    ).scalar_one_or_none()
    if other is not None:
        raise Conflict(
            "This product already has an active recipe; deactivate it first",
            code="ACTIVE_RECIPE_EXISTS",
            extras={"code": other},
        )


async def _write_lines(
    session: AsyncSession, tenant_id: UUID, recipe_id: UUID, lines: list[RecipeLineIn]
) -> None:
    await session.execute(
        text("DELETE FROM workflow.recipe_lines WHERE tenant_id = :t AND recipe_id = :r"),
        {"t": tenant_id, "r": recipe_id},
    )
    for n, line in enumerate(lines, start=1):
        await session.execute(
            text(
                "INSERT INTO workflow.recipe_lines (tenant_id, recipe_id, line_no, sku_id, quantity, "
                "wastage_quantity) VALUES (:t, :r, :n, :s, :q, :w)"
            ),
            {"t": tenant_id, "r": recipe_id, "n": n, "s": line.sku_id, "q": line.quantity,
             "w": line.wastage_quantity},
        )  # fmt: skip


def _respond(response: Response, out: RecipeOut) -> RecipeOut:
    set_etag(response, out.version)
    return out


# --- endpoints ---------------------------------------------------------------------------------------


_COLUMNS = {
    "code": Col("r.code"),
    "name": Col("r.name"),
    "makes": Col("concat_ws(' ', s.sku_code, s.name)"),
    "lines": Col(
        "(SELECT count(*) FROM workflow.recipe_lines l "
        "WHERE l.tenant_id = r.tenant_id AND l.recipe_id = r.id)",
        "number",
    ),
    "status": Col("r.status", "exact"),
    "updated": Col("r.updated_at", "date"),
}


@router.get("/recipes", summary="Recipes, by code")
async def list_recipes(
    principal: Reader,
    session: Session,
    status: RecipeStatus | None = None,
    output_sku_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=100, description="Code, name or product")] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[RecipeSummary]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    where = ["r.tenant_id = :t", *filters_sql(_COLUMNS, filters, params)]
    if status is not None:
        where.append("r.status = :status")
        params["status"] = status
    if output_sku_id is not None:
        where.append("r.output_sku_id = :sku")
        params["sku"] = output_sku_id
    if q:
        where.append(
            "(r.code ILIKE :q ESCAPE '\\' OR r.name ILIKE :q ESCAPE '\\' OR s.sku_code ILIKE :q ESCAPE '\\' "
            "OR s.name ILIKE :q ESCAPE '\\')"
        )
        params["q"] = like_pattern(q)
    condition = " AND ".join(where)
    total = (
        await session.execute(
            text(
                "SELECT count(*) FROM workflow.recipes r LEFT JOIN workflow.skus s "  # noqa: S608
                f"ON s.tenant_id = r.tenant_id AND s.id = r.output_sku_id WHERE {condition}"
            ),
            params,
        )
    ).scalar_one()
    rows = await session.execute(
        text(
            f"{_SUMMARY_SQL} WHERE {condition} "  # noqa: S608
            f"ORDER BY {order_sql(_COLUMNS, sort, 'r.code')} LIMIT :_l OFFSET :_o"
        ),
        {**params, "_l": limit, "_o": offset},
    )
    items = [RecipeSummary.model_validate(_summary(r)) for r in rows.mappings()]
    return Page[RecipeSummary](items=items, total=int(total), limit=limit, offset=offset)


@router.get("/recipes/requirements", summary="What making a quantity of a product takes (active recipe)")
async def get_requirements(
    principal: Reader,
    session: Session,
    sku_id: UUID,
    quantity: Annotated[Decimal, Query(gt=0, max_digits=18, decimal_places=6)],
) -> RequirementsOut:
    recipe = await active_for(session, principal.tenant_id, sku_id)
    needs = await requirements(session, Catalog(session, principal.tenant_id), recipe, quantity)
    return RequirementsOut(
        recipe_id=recipe["id"],
        recipe_code=recipe["code"],
        output_sku_id=recipe["output_sku_id"],
        output_sku_code=recipe["output_sku_code"],
        quantity=quantity,
        lines=[
            RequirementOut(
                sku_id=n.sku_id,
                sku_code=n.sku_code,
                base_uom_code=n.base_uom_code,
                quantity=n.quantity,
                wastage_quantity=n.wastage_quantity,
                total_quantity=n.total,
            )
            for n in needs
        ],
    )


@router.get("/recipes/{recipe_id}", summary="A recipe with its lines")
async def get_recipe(recipe_id: UUID, principal: Reader, session: Session, response: Response) -> RecipeOut:
    return _respond(response, await _out(session, await _load(session, principal.tenant_id, recipe_id)))


@router.post("/recipes", status_code=201, summary="Add a recipe")
async def create_recipe(
    body: RecipeIn, principal: Approver, session: Session, request: Request, response: Response
) -> RecipeOut:
    await _check(session, principal.tenant_id, body, None)
    recipe_id = uuid4()
    await session.execute(
        text(
            "INSERT INTO workflow.recipes (tenant_id, id, code, name, output_sku_id, output_quantity, notes, "
            "status, created_by, updated_by) "
            "VALUES (:t, :id, :code, :name, :sku, :q, :notes, :status, :a, :a)"
        ),
        {
            "t": principal.tenant_id,
            "id": recipe_id,
            "code": body.code,
            "name": body.name,
            "sku": body.output_sku_id,
            "q": body.output_quantity,
            "notes": body.notes,
            "status": body.status,
            "a": principal.user_id,
        },
    )
    await _write_lines(session, principal.tenant_id, recipe_id, body.lines)
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{recipe_id}"
    return _respond(response, await _out(session, await _load(session, principal.tenant_id, recipe_id)))


async def _touch(session: AsyncSession, row: Row, actor: str, values: dict[str, Any]) -> Row:
    sets = "".join(f"{c} = :{c}, " for c in values)
    await session.execute(
        text(
            f"UPDATE workflow.recipes SET {sets}version = version + 1, updated_by = :_a, "  # noqa: S608
            "updated_at = now() WHERE tenant_id = :_t AND id = :_id"
        ),
        {**values, "_a": actor, "_t": row["tenant_id"], "_id": row["id"]},
    )
    return await _load(session, row["tenant_id"], row["id"])


@router.put("/recipes/{recipe_id}", summary="Replace a recipe (issues already raised keep their lines)")
async def replace_recipe(
    recipe_id: UUID,
    body: RecipeIn,
    principal: Approver,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> RecipeOut:
    row = await _load(session, principal.tenant_id, recipe_id, lock=True)
    check_version(if_match, row["version"])
    await _check(session, principal.tenant_id, body, recipe_id)
    await _write_lines(session, principal.tenant_id, recipe_id, body.lines)
    values = {
        "code": body.code,
        "name": body.name,
        "output_sku_id": body.output_sku_id,
        "output_quantity": body.output_quantity,
        "notes": body.notes,
        "status": body.status,
    }
    return _respond(response, await _out(session, await _touch(session, row, principal.user_id, values)))


@router.patch("/recipes/{recipe_id}", summary="Activate or deactivate a recipe")
async def set_status(
    recipe_id: UUID,
    body: StatusIn,
    principal: Approver,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> RecipeOut:
    row = await _load(session, principal.tenant_id, recipe_id, lock=True)
    check_version(if_match, row["version"])
    if body.status != row["status"]:
        if body.status == "active":
            await _only_active(session, principal.tenant_id, row["output_sku_id"], recipe_id)
        row = await _touch(session, row, principal.user_id, {"status": body.status})
    return _respond(response, await _out(session, row))
