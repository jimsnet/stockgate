"""Document number prefixes: one per kind of document, chosen by the tenant's admins."""

from __future__ import annotations

from .helpers import NUT, WH1, Env, ok
from .test_recipes import BREAD, products, recipe

DEFAULTS = {"receipt": "RC", "inspection": "QC", "issue": "IS", "production": "PR", "transfer": "TR"}


async def test_documents_are_numbered_by_stage_and_production_has_its_own_sequence(env: Env) -> None:
    current = await env.client.get("/api/workflow/v1/numbering", headers=env.auth(["viewer"]))
    assert current.status_code == 200 and current.headers["ETag"] == '"0"'
    assert {k: current.json()[k] for k in DEFAULTS} == DEFAULTS

    await products(env)
    ok(await env.post("/recipes", recipe(), env.supervisor), 201)
    used = ok(
        await env.post("/issues", {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "1"}]}), 201
    )
    made = ok(
        await env.post("/issues", {"facility_id": WH1, "produce": {"sku_id": BREAD, "quantity": "10"}}), 201
    )
    assert (used["number"], made["number"]) == ("IS-000001", "PR-000001")

    assert (await env.put("/numbering", DEFAULTS, env.supervisor)).status_code == 403
    clash = await env.put("/numbering", {**DEFAULTS, "production": "IS"}, env.admin)
    assert (clash.status_code, clash.json()["code"]) == (422, "PREFIX_DUPLICATE")
    assert (await env.put("/numbering", {**DEFAULTS, "receipt": "grn"}, env.admin)).status_code == 422
    saved = ok(await env.put("/numbering", {**DEFAULTS, "issue": "MI", "production": "MO"}, env.admin))
    assert (saved["version"], saved["updated_by"], saved["issue"]) == (1, "admin-1", "MI")

    again = ok(
        await env.post("/issues", {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "1"}]}), 201
    )
    assert again["number"] == "MI-000002"  # the sequence carries on under the new prefix
    stale = await env.client.put(
        "/api/workflow/v1/numbering", json=DEFAULTS, headers={**env.admin, "If-Match": '"0"'}
    )
    assert stale.status_code == 412
