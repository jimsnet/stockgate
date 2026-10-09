"""Tax engine and its administration (Administration > Tax).

A tenant has one regime per country (its own country's regime is used for its documents). The first read
seeds the regime from the country's built-in pack (``tax_packs``); administrators then edit categories,
dated rates, components and regions. Every document line carries a tax category; the line's rate is the
category's active rate on the document date, split into the components that apply to the place of supply:

* ``intra``: seller and buyer in the same region (e.g. CGST + SGST),
* ``inter``: different regions or countries (e.g. IGST).

Tax is computed per line and per component, each amount rounded to the cent (half up).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.context import Session
from wms_common.errors import Conflict, NotFound, ProblemError
from wms_common.patching import IfMatch, check_version, set_etag

from . import tenant_settings
from .common import Address, Admin, Body, Money, Rate, Reader, ShortText, money
from .tax_packs import PACKS, Pack, generic

router = APIRouter(prefix="/tax", tags=["tax"])

Place = Literal["intra", "inter"]
Rule = Literal["intra_region", "inter_region", "always"]
CategoryCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Z0-9][A-Z0-9_.-]{0,19}$")
]
ComponentCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Z][A-Z0-9_]{0,11}$")]
RegionCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Z0-9]{1,10}$")]


# --- the engine ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Component:
    code: str
    name: str
    rule: str
    share: Decimal


@dataclass(frozen=True)
class RateRow:
    id: UUID
    rate: Decimal
    valid_from: date
    valid_to: date | None
    status: str


@dataclass(frozen=True)
class Category:
    code: str
    name: str
    description: str | None
    status: str
    rates: tuple[RateRow, ...]


@dataclass(frozen=True)
class Regime:
    country: str
    name: str
    total_rounding: Decimal
    version: int
    components: tuple[Component, ...]
    categories: dict[str, Category]
    regions: dict[str, str] = field(default_factory=dict)

    @property
    def regional(self) -> bool:
        """Whether the place of supply matters (some component depends on it)."""
        return any(c.rule != "always" for c in self.components)


@dataclass(frozen=True)
class TaxPart:
    code: str
    name: str
    rate: Decimal
    amount: Decimal

    def dump(self) -> dict[str, str]:
        return {
            "code": self.code,
            "name": self.name,
            "rate": str(self.rate.normalize()),
            "amount": str(self.amount),
        }


@dataclass(frozen=True)
class LineTax:
    rate: Decimal
    parts: tuple[TaxPart, ...]

    @property
    def amount(self) -> Decimal:
        return sum((p.amount for p in self.parts), Decimal(0))

    def dump(self) -> list[dict[str, str]]:
        return [p.dump() for p in self.parts]


async def _seed(session: AsyncSession, tenant_id: UUID, pack: Pack) -> None:
    created = await session.execute(
        text(
            "INSERT INTO commerce.tax_regimes (tenant_id, country, name, total_rounding) "
            "VALUES (:t, :c, :n, :r) ON CONFLICT DO NOTHING"
        ),
        {"t": tenant_id, "c": pack.country, "n": pack.name, "r": pack.total_rounding},
    )
    if not created.rowcount:  # type: ignore[attr-defined]
        return  # someone else seeded it in the meantime
    for code, name in pack.regions:
        await session.execute(
            text("INSERT INTO commerce.tax_regions (tenant_id, country, code, name) VALUES (:t, :c, :k, :n)"),
            {"t": tenant_id, "c": pack.country, "k": code, "n": name},
        )
    for position, comp in enumerate(pack.components):
        await session.execute(
            text(
                "INSERT INTO commerce.tax_components (tenant_id, country, code, name, rule, share, position) "
                "VALUES (:t, :c, :k, :n, :r, :s, :p)"
            ),
            {
                "t": tenant_id,
                "c": pack.country,
                "k": comp.code,
                "n": comp.name,
                "r": comp.rule,
                "s": comp.share,
                "p": position,
            },  # fmt: skip
        )
    for cat in pack.categories:
        await session.execute(
            text(
                "INSERT INTO commerce.tax_categories (tenant_id, country, code, name, description, status) "
                "VALUES (:t, :c, :k, :n, :d, :s)"
            ),
            {
                "t": tenant_id,
                "c": pack.country,
                "k": cat.code,
                "n": cat.name,
                "d": cat.description,
                "s": "active" if cat.active else "inactive",
            },  # fmt: skip
        )
        for rate in cat.rates:
            await session.execute(
                text(
                    "INSERT INTO commerce.tax_rates (tenant_id, id, country, category_code, rate, "
                    "valid_from, valid_to, status, created_by) "
                    "VALUES (:t, :i, :c, :k, :r, :f, :to, :s, 'system')"
                ),
                {
                    "t": tenant_id,
                    "i": uuid4(),
                    "c": pack.country,
                    "k": cat.code,
                    "r": rate.rate,
                    "f": rate.valid_from,
                    "to": rate.valid_to,
                    "s": "active" if rate.active else "inactive",
                },  # fmt: skip
            )


async def load_regime(session: AsyncSession, tenant_id: UUID, country: str | None = None) -> Regime:
    """The tenant's regime for ``country`` (default: the tenant's own country), seeded on first use."""
    if country is None:
        country = (await tenant_settings.profile(session, tenant_id)).country
    params = {"t": tenant_id, "c": country}
    head = (
        (
            await session.execute(
                text("SELECT * FROM commerce.tax_regimes WHERE tenant_id = :t AND country = :c"), params
            )
        )
        .mappings()
        .one_or_none()
    )
    if head is None:
        await _seed(session, tenant_id, PACKS.get(country) or generic(country))
        head = (
            (
                await session.execute(
                    text("SELECT * FROM commerce.tax_regimes WHERE tenant_id = :t AND country = :c"), params
                )
            )
            .mappings()
            .one()
        )
    components = tuple(
        Component(r["code"], r["name"], r["rule"], r["share"])
        for r in (
            await session.execute(
                text(
                    "SELECT * FROM commerce.tax_components WHERE tenant_id = :t AND country = :c "
                    "ORDER BY position, code"
                ),
                params,
            )
        ).mappings()
    )
    rates: dict[str, list[RateRow]] = {}
    for r in (
        await session.execute(
            text(
                "SELECT * FROM commerce.tax_rates WHERE tenant_id = :t AND country = :c "
                "ORDER BY category_code, valid_from DESC"
            ),
            params,
        )
    ).mappings():
        rates.setdefault(r["category_code"], []).append(
            RateRow(r["id"], r["rate"], r["valid_from"], r["valid_to"], r["status"])
        )
    categories = {
        r["code"]: Category(
            r["code"], r["name"], r["description"], r["status"], tuple(rates.get(r["code"], ()))
        )
        for r in (
            await session.execute(
                text(
                    "SELECT * FROM commerce.tax_categories "
                    "WHERE tenant_id = :t AND country = :c ORDER BY code"
                ),
                params,
            )
        ).mappings()
    }
    regions = {
        r["code"]: r["name"]
        for r in (
            await session.execute(
                text(
                    "SELECT code, name FROM commerce.tax_regions "
                    "WHERE tenant_id = :t AND country = :c ORDER BY code"
                ),
                params,
            )
        ).mappings()
    }
    return Regime(
        country=country,
        name=head["name"],
        total_rounding=head["total_rounding"],
        version=head["version"],
        components=components,
        categories=categories,
        regions=regions,
    )


def place_of_supply(seller: Address, buyer: Address, home_country: str) -> Place | None:
    """``inter`` across countries or regions, ``intra`` within one region, None when a region is unknown."""
    seller_country = seller.country or home_country
    buyer_country = buyer.country or home_country
    if seller_country != buyer_country:
        return "inter"
    if not seller.region or not buyer.region:
        return None
    return "intra" if seller.region == buyer.region else "inter"


def require_place(regime: Regime, place: Place | None, what: str) -> None:
    if place is None and regime.regional:
        raise ProblemError(
            f"The place of supply is unknown: give the {what} an address with a region (state)",
            status=422,
            code="PLACE_OF_SUPPLY_UNKNOWN",
        )


def rate_on(regime: Regime, category_code: str, on: date) -> Decimal:
    category = regime.categories.get(category_code)
    if category is None:
        raise ProblemError(
            f"Unknown tax category {category_code}",
            status=422,
            code="TAX_CATEGORY_UNKNOWN",
            extras={"tax_category": category_code},
        )
    for rate in category.rates:
        if (
            rate.status == "active"
            and rate.valid_from <= on
            and (rate.valid_to is None or rate.valid_to >= on)
        ):
            return rate.rate
    raise ProblemError(
        f"Tax category {category_code} has no active rate on {on.isoformat()}",
        status=422,
        code="TAX_RATE_MISSING",
        extras={"tax_category": category_code, "date": on.isoformat()},
    )


def line_tax(
    regime: Regime, category_code: str | None, net: Decimal, on: date, place: Place | None
) -> LineTax:
    """Tax of one line. An unknown place counts as ``intra`` (drafts); documents check it when committed."""
    if not regime.categories:
        return LineTax(Decimal(0), ())
    if category_code is None:
        raise ProblemError(
            "Every line needs a tax category (set one on the item or on the line)",
            status=422,
            code="TAX_CATEGORY_MISSING",
        )
    rate = rate_on(regime, category_code, on)
    effective = place or "intra"
    parts = []
    for comp in regime.components:
        applies = (
            comp.rule == "always"
            or (comp.rule == "intra_region" and effective == "intra")
            or (comp.rule == "inter_region" and effective == "inter")
        )
        if applies:
            part_rate = rate * comp.share
            parts.append(TaxPart(comp.code, comp.name, part_rate, money(net * part_rate / 100)))
    return LineTax(rate, tuple(parts))


def summarize(lines: list[list[dict[str, str]]]) -> list[dict[str, str]]:
    """Totals per component and rate over document lines (``taxes`` of each line)."""
    totals: dict[tuple[str, str], dict[str, Any]] = {}
    for taxes in lines:
        for part in taxes:
            key = (part["code"], part["rate"])
            entry = totals.setdefault(key, {"code": part["code"], "name": part["name"], "rate": part["rate"],
                                             "amount": Decimal(0)})  # fmt: skip
            entry["amount"] += Decimal(part["amount"])
    return [{**v, "amount": str(money(v["amount"]))} for v in totals.values()]


# --- administration ----------------------------------------------------------------------------------


class RateOut(BaseModel):
    id: UUID
    rate: Rate
    valid_from: date
    valid_to: date | None
    status: str


class CategoryOut(BaseModel):
    code: str
    name: str
    description: str | None
    status: str
    current_rate: Rate | None
    rates: list[RateOut]


class ComponentOut(BaseModel):
    code: str
    name: str
    rule: Rule
    share: Rate


class RegionOut(BaseModel):
    code: str
    name: str


class RegimeOut(BaseModel):
    country: str
    name: str
    total_rounding: Money
    version: int
    components: list[ComponentOut]
    categories: list[CategoryOut]
    regions: list[RegionOut]


def _current(category: Category, on: date) -> Decimal | None:
    for rate in category.rates:
        if (
            rate.status == "active"
            and rate.valid_from <= on
            and (rate.valid_to is None or rate.valid_to >= on)
        ):
            return rate.rate
    return None


def _regime_out(regime: Regime) -> RegimeOut:
    today = date.today()
    return RegimeOut(
        country=regime.country,
        name=regime.name,
        total_rounding=regime.total_rounding,
        version=regime.version,
        components=[
            ComponentOut(code=c.code, name=c.name, rule=c.rule, share=c.share) for c in regime.components
        ],
        categories=[
            CategoryOut(
                code=c.code,
                name=c.name,
                description=c.description,
                status=c.status,
                current_rate=_current(c, today),
                rates=[
                    RateOut(
                        id=r.id, rate=r.rate, valid_from=r.valid_from, valid_to=r.valid_to, status=r.status
                    )
                    for r in c.rates
                ],
            )
            for c in regime.categories.values()
        ],
        regions=[RegionOut(code=k, name=v) for k, v in regime.regions.items()],
    )


async def _touch(session: AsyncSession, tenant_id: UUID, country: str, actor: str) -> None:
    await session.execute(
        text(
            "UPDATE commerce.tax_regimes SET version = version + 1, updated_by = :a, updated_at = now() "
            "WHERE tenant_id = :t AND country = :c"
        ),
        {"t": tenant_id, "c": country, "a": actor},
    )


async def _lock(session: AsyncSession, tenant_id: UUID, if_match: str | None) -> Regime:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('commerce.tax:' || CAST(:t AS text)))"), {"t": tenant_id}
    )
    regime = await load_regime(session, tenant_id)
    check_version(if_match, regime.version)
    return regime


async def _respond(session: AsyncSession, tenant_id: UUID, response: Response) -> RegimeOut:
    regime = await load_regime(session, tenant_id)
    set_etag(response, regime.version)
    return _regime_out(regime)


@router.get("/regime", summary="The tenant's tax regime: categories with dated rates, components and regions")
async def get_regime(principal: Reader, session: Session, response: Response) -> RegimeOut:
    return await _respond(session, principal.tenant_id, response)


class RegimeIn(Body):
    name: ShortText
    total_rounding: Decimal = Field(gt=0, le=100, decimal_places=2)


@router.put("/regime", summary="Rename the regime or change how sales invoice totals are rounded")
async def put_regime(
    body: RegimeIn, principal: Admin, session: Session, response: Response, if_match: IfMatch = None
) -> RegimeOut:
    regime = await _lock(session, principal.tenant_id, if_match)
    await session.execute(
        text(
            "UPDATE commerce.tax_regimes SET name = :n, total_rounding = :r "
            "WHERE tenant_id = :t AND country = :c"
        ),
        {"t": principal.tenant_id, "c": regime.country, "n": body.name, "r": body.total_rounding},
    )
    await _touch(session, principal.tenant_id, regime.country, principal.user_id)
    return await _respond(session, principal.tenant_id, response)


class CategoryIn(Body):
    code: CategoryCode
    name: ShortText
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    rate: Decimal = Field(ge=0, le=100, decimal_places=4)
    valid_from: date


@router.post("/categories", status_code=201, summary="Add a tax category with its first rate")
async def create_category(
    body: CategoryIn, principal: Admin, session: Session, response: Response, if_match: IfMatch = None
) -> RegimeOut:
    regime = await _lock(session, principal.tenant_id, if_match)
    if body.code in regime.categories:
        raise Conflict("A category with this code already exists", code="TAX_CATEGORY_TAKEN")
    await session.execute(
        text(
            "INSERT INTO commerce.tax_categories (tenant_id, country, code, name, description) "
            "VALUES (:t, :c, :k, :n, :d)"
        ),
        {
            "t": principal.tenant_id,
            "c": regime.country,
            "k": body.code,
            "n": body.name,
            "d": body.description,
        },
    )
    await _add_rate(
        session, principal.tenant_id, regime.country, body.code, body.rate, body.valid_from, principal.user_id
    )
    await _touch(session, principal.tenant_id, regime.country, principal.user_id)
    return await _respond(session, principal.tenant_id, response)


class CategoryPatch(Body):
    name: ShortText | None = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    status: Literal["active", "inactive"] | None = None


@router.patch("/categories/{code}", summary="Rename, describe or (de)activate a tax category")
async def patch_category(
    code: str,
    body: CategoryPatch,
    principal: Admin,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> RegimeOut:
    regime = await _lock(session, principal.tenant_id, if_match)
    if code not in regime.categories:
        raise NotFound("Tax category not found", code="TAX_CATEGORY_NOT_FOUND")
    sets = {
        k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k == "description"
    }
    if sets:
        assignments = ", ".join(f"{k} = :{k}" for k in sets)  # keys are this model's fields
        await session.execute(
            text(
                f"UPDATE commerce.tax_categories SET {assignments} "  # noqa: S608
                "WHERE tenant_id = :t AND country = :c AND code = :k"
            ),
            {**sets, "t": principal.tenant_id, "c": regime.country, "k": code},
        )
        await _touch(session, principal.tenant_id, regime.country, principal.user_id)
    return await _respond(session, principal.tenant_id, response)


async def _add_rate(
    session: AsyncSession,
    tenant_id: UUID,
    country: str,
    code: str,
    rate: Decimal,
    valid_from: date,
    actor: str,
) -> None:
    """A new rate takes over from ``valid_from``: the rate in force until then is closed the day before."""
    later = (
        await session.execute(
            text(
                "SELECT count(*) FROM commerce.tax_rates WHERE tenant_id = :t AND country = :c "
                "AND category_code = :k AND status = 'active' AND valid_from >= :f"
            ),
            {"t": tenant_id, "c": country, "k": code, "f": valid_from},
        )
    ).scalar_one()
    if later:
        raise Conflict(
            "A rate already starts on or after this date; deactivate it first",
            code="TAX_RATE_OVERLAP",
            extras={"tax_category": code},
        )
    await session.execute(
        text(
            "UPDATE commerce.tax_rates SET valid_to = CAST(:f AS date) - 1 "
            "WHERE tenant_id = :t AND country = :c AND category_code = :k AND status = 'active' "
            "AND (valid_to IS NULL OR valid_to >= :f)"
        ),
        {"t": tenant_id, "c": country, "k": code, "f": valid_from},
    )
    await session.execute(
        text(
            "INSERT INTO commerce.tax_rates "
            "(tenant_id, id, country, category_code, rate, valid_from, created_by) "
            "VALUES (:t, :i, :c, :k, :r, :f, :a)"
        ),
        {"t": tenant_id, "i": uuid4(), "c": country, "k": code, "r": rate, "f": valid_from, "a": actor},
    )


class RateIn(Body):
    rate: Decimal = Field(ge=0, le=100, decimal_places=4)
    valid_from: date


@router.post("/categories/{code}/rates", status_code=201, summary="Change a category's rate from a date on")
async def add_rate(
    code: str,
    body: RateIn,
    principal: Admin,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> RegimeOut:
    regime = await _lock(session, principal.tenant_id, if_match)
    if code not in regime.categories:
        raise NotFound("Tax category not found", code="TAX_CATEGORY_NOT_FOUND")
    await _add_rate(
        session, principal.tenant_id, regime.country, code, body.rate, body.valid_from, principal.user_id
    )
    await _touch(session, principal.tenant_id, regime.country, principal.user_id)
    return await _respond(session, principal.tenant_id, response)


class RateStatusIn(Body):
    status: Literal["active", "inactive"]


@router.patch("/rates/{rate_id}", summary="Deactivate (or reactivate) a rate entered by mistake")
async def patch_rate(
    rate_id: UUID,
    body: RateStatusIn,
    principal: Admin,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> RegimeOut:
    regime = await _lock(session, principal.tenant_id, if_match)
    updated = await session.execute(
        text("UPDATE commerce.tax_rates SET status = :s WHERE tenant_id = :t AND country = :c AND id = :i"),
        {"t": principal.tenant_id, "c": regime.country, "i": rate_id, "s": body.status},
    )
    if not updated.rowcount:  # type: ignore[attr-defined]
        raise NotFound("Tax rate not found", code="TAX_RATE_NOT_FOUND")
    await _touch(session, principal.tenant_id, regime.country, principal.user_id)
    return await _respond(session, principal.tenant_id, response)


class ComponentIn(Body):
    code: ComponentCode
    name: ShortText
    rule: Rule
    share: Decimal = Field(gt=0, le=1, decimal_places=4)


class ComponentsIn(Body):
    components: list[ComponentIn] = Field(max_length=10)


@router.put("/components", summary="Replace how rates split into components by place of supply")
async def put_components(
    body: ComponentsIn, principal: Admin, session: Session, response: Response, if_match: IfMatch = None
) -> RegimeOut:
    regime = await _lock(session, principal.tenant_id, if_match)
    codes = [c.code for c in body.components]
    if len(set(codes)) != len(codes):
        raise ProblemError("Component codes must differ", status=422, code="TAX_COMPONENT_DUPLICATE")
    for scope in ("intra_region", "inter_region"):
        total = sum((c.share for c in body.components if c.rule in (scope, "always")), Decimal(0))
        if body.components and total != 1:
            raise ProblemError(
                "The shares of the components that apply to a supply must add up to 1",
                status=422,
                code="TAX_SHARES_INVALID",
                extras={"supply": scope.split("_")[0], "total": str(total)},
            )
    params = {"t": principal.tenant_id, "c": regime.country}
    await session.execute(
        text("DELETE FROM commerce.tax_components WHERE tenant_id = :t AND country = :c"), params
    )
    for position, comp in enumerate(body.components):
        await session.execute(
            text(
                "INSERT INTO commerce.tax_components (tenant_id, country, code, name, rule, share, position) "
                "VALUES (:t, :c, :k, :n, :r, :s, :p)"
            ),
            {**params, "k": comp.code, "n": comp.name, "r": comp.rule, "s": comp.share, "p": position},
        )
    await _touch(session, principal.tenant_id, regime.country, principal.user_id)
    return await _respond(session, principal.tenant_id, response)


class RegionIn(Body):
    code: RegionCode
    name: ShortText


class RegionsIn(Body):
    regions: list[RegionIn] = Field(max_length=200)


@router.put("/regions", summary="Replace the regions (states) addresses may name")
async def put_regions(
    body: RegionsIn, principal: Admin, session: Session, response: Response, if_match: IfMatch = None
) -> RegimeOut:
    regime = await _lock(session, principal.tenant_id, if_match)
    params = {"t": principal.tenant_id, "c": regime.country}
    await session.execute(
        text("DELETE FROM commerce.tax_regions WHERE tenant_id = :t AND country = :c"), params
    )
    for region in {r.code: r for r in body.regions}.values():
        await session.execute(
            text("INSERT INTO commerce.tax_regions (tenant_id, country, code, name) VALUES (:t, :c, :k, :n)"),
            {**params, "k": region.code, "n": region.name},
        )
    await _touch(session, principal.tenant_id, regime.country, principal.user_id)
    return await _respond(session, principal.tenant_id, response)


class PreviewOut(BaseModel):
    place: Place | None
    rate: Rate
    net: Money
    taxes: list[dict[str, str]]
    tax: Money
    total: Money


@router.get("/preview", summary="Try the engine: the tax on an amount for a category between two regions")
async def preview(
    principal: Reader,
    session: Session,
    category: Annotated[str, Query(max_length=20)],
    amount: Annotated[Decimal, Query(ge=0, le=Decimal("1e12"))],
    seller_region: Annotated[str | None, Query(max_length=10)] = None,
    buyer_region: Annotated[str | None, Query(max_length=10)] = None,
    on: Annotated[date | None, Query()] = None,
) -> PreviewOut:
    regime = await load_regime(session, principal.tenant_id)
    place = place_of_supply(Address(region=seller_region), Address(region=buyer_region), regime.country)
    net = money(amount)
    tax = line_tax(regime, category, net, on or date.today(), place)
    return PreviewOut(
        place=place, rate=tax.rate, net=net, taxes=tax.dump(), tax=tax.amount, total=net + tax.amount
    )
