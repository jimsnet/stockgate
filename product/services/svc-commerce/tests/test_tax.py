from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from wms_common.errors import ProblemError
from wms_common.testing import TENANT

from wms_commerce.common import Address, round_to
from wms_commerce.gstin import check_character, valid_gstin
from wms_commerce.tax import line_tax, load_regime, place_of_supply

from .helpers import GSTIN_WH1, Env, ok, problem


async def test_india_regime_is_seeded_on_first_read(env: Env) -> None:
    regime = ok(await env.get("/tax/regime", env.viewer))
    assert (regime["country"], regime["name"], regime["total_rounding"]) == ("IN", "India GST", "1.00")
    assert [c["code"] for c in regime["components"]] == ["CGST", "SGST", "IGST"]
    by_code = {c["code"]: c for c in regime["categories"]}
    assert by_code["GST18"]["current_rate"] == "18"
    assert by_code["GST40"]["current_rate"] == "40"
    assert by_code["GST0_25"]["current_rate"] == "0.25"
    assert by_code["GST12"]["status"] == "inactive" and by_code["GST12"]["current_rate"] is None
    assert by_code["GST28"]["rates"][0]["valid_to"] == "2025-09-21"
    regions = {r["code"]: r["name"] for r in regime["regions"]}
    assert regions["27"] == "Maharashtra" and regions["29"] == "Karnataka"
    # a second read does not seed again
    again = ok(await env.get("/tax/regime"))
    assert len(again["categories"]) == len(regime["categories"])


async def test_intra_state_splits_cgst_sgst_inter_state_charges_igst(env: Env) -> None:
    intra = ok(
        await env.get("/tax/preview", category="GST18", amount="1000", seller_region="27", buyer_region="27")
    )
    assert intra["place"] == "intra"
    assert [(t["code"], t["rate"], t["amount"]) for t in intra["taxes"]] == [
        ("CGST", "9", "90.00"),
        ("SGST", "9", "90.00"),
    ]
    assert (intra["tax"], intra["total"]) == ("180.00", "1180.00")
    inter = ok(
        await env.get("/tax/preview", category="GST18", amount="1000", seller_region="27", buyer_region="29")
    )
    assert inter["place"] == "inter"
    assert [(t["code"], t["amount"]) for t in inter["taxes"]] == [("IGST", "180.00")]


async def test_rounding_is_per_line_and_component(env: Env) -> None:
    async with env.db.session() as session:
        regime = await load_regime(session, UUID(TENANT))
    tax = line_tax(regime, "GST5", Decimal("10.05"), date(2026, 10, 9), "intra")
    # 2.5 % of 10.05 = 0.25125 -> 0.25 per component
    assert [p.amount for p in tax.parts] == [Decimal("0.25"), Decimal("0.25")]
    tax = line_tax(regime, "GST5", Decimal("10.10"), date(2026, 10, 9), "intra")
    assert [p.amount for p in tax.parts] == [Decimal("0.25"), Decimal("0.25")]  # 0.2525 -> 0.25
    tax = line_tax(regime, "GST18", Decimal("0.25"), date(2026, 10, 9), "intra")
    assert [p.amount for p in tax.parts] == [Decimal("0.02"), Decimal("0.02")]  # 0.0225 -> 0.02
    assert round_to(Decimal("1180.49"), Decimal("1.00")) == Decimal("1180.00")
    assert round_to(Decimal("1180.50"), Decimal("1.00")) == Decimal("1181.00")


async def test_rates_are_dated(env: Env) -> None:
    async with env.db.session() as session:
        regime = await load_regime(session, UUID(TENANT))
    # the withdrawn slabs are kept for reference but never applied, even inside their dates
    with pytest.raises(ProblemError) as raised:
        line_tax(regime, "GST12", Decimal(100), date(2025, 9, 1), "inter")
    assert raised.value.code == "TAX_RATE_MISSING"
    with pytest.raises(ProblemError) as raised:
        line_tax(regime, "GST40", Decimal(100), date(2025, 9, 1), "inter")
    assert raised.value.code == "TAX_RATE_MISSING"
    with pytest.raises(ProblemError) as raised:
        line_tax(regime, None, Decimal(100), date(2026, 9, 1), "inter")
    assert raised.value.code == "TAX_CATEGORY_MISSING"
    regime_out = ok(await env.get("/tax/regime"))
    changed = ok(
        await env.post("/tax/categories/GST5/rates", {"rate": "6", "valid_from": "2027-04-01"}),
        201,
    )
    gst5 = next(c for c in changed["categories"] if c["code"] == "GST5")
    assert [(r["rate"], r["valid_from"], r["valid_to"]) for r in gst5["rates"]] == [
        ("6", "2027-04-01", None),
        ("5", "2017-07-01", "2027-03-31"),
    ]
    assert changed["version"] == regime_out["version"] + 1
    problem(
        await env.post("/tax/categories/GST5/rates", {"rate": "7", "valid_from": "2027-01-01"}),
        409,
        "TAX_RATE_OVERLAP",
    )
    after = ok(
        await env.get(
            "/tax/preview",
            category="GST5",
            amount="100",
            seller_region="27",
            buyer_region="29",
            on="2027-05-01",
        )
    )
    assert after["tax"] == "6.00"


async def test_admin_edits_categories_components_and_regions(env: Env) -> None:
    created = ok(
        await env.post(
            "/tax/categories",
            {"code": "SERV18", "name": "Services 18 %", "rate": "18", "valid_from": "2017-07-01"},
        ),
        201,
    )
    assert any(c["code"] == "SERV18" for c in created["categories"])
    problem(
        await env.post(
            "/tax/categories", {"code": "SERV18", "name": "x", "rate": "1", "valid_from": "2020-01-01"}
        ),
        409,
        "TAX_CATEGORY_TAKEN",
    )
    problem(
        await env.post(
            "/tax/categories",
            {"code": "X1", "name": "x", "rate": "1", "valid_from": "2020-01-01"},
            env.supervisor,
        ),
        403,
        "ROLE_NOT_ALLOWED",
    )
    patched = ok(await env.patch("/tax/categories/SERV18", {"status": "inactive"}))
    assert next(c for c in patched["categories"] if c["code"] == "SERV18")["status"] == "inactive"

    bad = {
        "components": [
            {"code": "CGST", "name": "C", "rule": "intra_region", "share": "0.5"},
            {"code": "IGST", "name": "I", "rule": "inter_region", "share": "1"},
        ]
    }
    problem(await env.put("/tax/components", bad), 422, "TAX_SHARES_INVALID")
    vat = {"components": [{"code": "VAT", "name": "VAT", "rule": "always", "share": "1"}]}
    saved = ok(await env.put("/tax/components", vat))
    assert [c["code"] for c in saved["components"]] == ["VAT"]
    flat = ok(await env.get("/tax/preview", category="GST18", amount="100"))
    assert [(t["code"], t["amount"]) for t in flat["taxes"]] == [("VAT", "18.00")]

    regions = ok(await env.put("/tax/regions", {"regions": [{"code": "27", "name": "Maharashtra"}]}))
    assert regions["regions"] == [{"code": "27", "name": "Maharashtra"}]
    stale = await env.client.put(
        "/api/commerce/v1/tax/regime",
        json={"name": "GST", "total_rounding": "0.01"},
        headers={**env.admin, "If-Match": '"1"'},
    )
    assert stale.status_code == 412


def test_place_of_supply() -> None:
    assert place_of_supply(Address(region="27"), Address(region="27"), "IN") == "intra"
    assert place_of_supply(Address(region="27"), Address(region="29"), "IN") == "inter"
    assert place_of_supply(Address(region="27"), Address(region=None, country="AE"), "IN") == "inter"
    assert place_of_supply(Address(region="27"), Address(region=None), "IN") is None


def test_gstin_check_character() -> None:
    assert valid_gstin(GSTIN_WH1)
    assert check_character(GSTIN_WH1[:14]) == GSTIN_WH1[14]
    assert not valid_gstin(GSTIN_WH1[:14] + "A")
    assert not valid_gstin("27AAPFU0939F1Z")
