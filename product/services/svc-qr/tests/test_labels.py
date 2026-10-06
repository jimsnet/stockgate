"""Label data and the print audit: stock labels need a reason to be printed again."""

from __future__ import annotations

from .helpers import Env, ok
from .test_resolve import receive


async def test_labels_carry_what_is_printed_and_every_print_is_recorded(env: Env) -> None:
    await receive(env)
    printed = ok(
        await env.post("/labels", {"values": ["wms://item/P-000001", "P-000001-G2", "BOLT", "WH-01"]})
    )
    assert printed["reprint"] is False
    assert [
        (lb["target"], lb["kind"], lb["code"], lb["title"], lb["subtitle"]) for lb in printed["labels"]
    ] == [
        ("item", "pack", "P-000001", "Flour", "FLOUR"),
        ("item", "expiry_group", "P-000001-G2", "Flour", "FLOUR"),
        ("sku", "sku", "BOLT", "Bolt", "BOLT"),
        ("facility", "facility", "WH-01", "Site WH-01", None),
    ]
    assert (
        printed["labels"][1]["expiry_date"] == "2027-06-01"
        and printed["labels"][1]["pack_code"] == "P-000001"
    )

    again = await env.post("/labels", {"values": ["P-000001-G2", "P-000001-G1"]})
    assert (again.status_code, again.json()["code"]) == (409, "REPRINT_REASON_REQUIRED")
    assert again.json()["extras"]["codes"] == ["P-000001-G2"]
    reprint = ok(await env.post("/labels", {"values": ["P-000001-G2"], "reason": "Label torn"}))
    assert reprint["reprint"] is True
    two = await env.post("/labels", {"values": ["P-000001-G1"], "copies": 2})
    assert two.json()["code"] == "REPRINT_REASON_REQUIRED"  # two copies of one stock label
    assert (
        ok(await env.post("/labels", {"values": ["BOLT", "BOLT"], "copies": 5}))["labels"][0]["code"]
        == "BOLT"
    )

    unknown = await env.post("/labels", {"values": ["L-404", "BOLT"]})
    assert (unknown.status_code, unknown.json()["extras"]["values"]) == (422, ["L-404"])
    assert (await env.post("/labels", {"values": ["BOLT"]}, env.auth(["viewer"]))).status_code == 403
    assert (await env.post("/labels", {"values": []})).status_code == 422

    history = ok(await env.get("/labels/prints", code="P-000001-G2"))
    assert [(h["reprint"], h["reason"], h["printed_by"]) for h in history] == [
        (True, "Label torn", "operator-1"),
        (False, None, "operator-1"),
    ]
