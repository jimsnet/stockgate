"""Formats of the stock codes inventory creates, chosen by the tenant's admins."""

from __future__ import annotations

from datetime import UTC, datetime

from .helpers import API, BOLT, FLOUR, SENSOR, Env

DEFAULTS = {"pack": "PK", "group": "G", "unit": "U", "lot": "LT"}


async def test_new_codes_follow_the_tenant_formats(env: Env) -> None:
    current = await env.get("/numbering")
    assert current.status_code == 200 and current.headers["ETag"] == '"0"'
    assert {k: current.json()[k] for k in DEFAULTS} == DEFAULTS
    admin = env.auth(["tenant_admin"])

    async def put(body: dict[str, str], headers: dict[str, str]) -> int:
        return (await env.client.put(API + "/numbering", json=body, headers=headers)).status_code

    assert await put({**DEFAULTS, "pack": "BX"}, env.viewer) == 403
    clash = await env.client.put(API + "/numbering", json={**DEFAULTS, "unit": "G"}, headers=admin)
    assert (clash.status_code, clash.json()["code"]) == (422, "PREFIX_DUPLICATE")
    assert await put({**DEFAULTS, "group": "g1"}, admin) == 422
    assert await put({"pack": "BX", "group": "EG", "unit": "SN", "lot": "BT"}, admin) == 200

    units = await env.receive(SENSOR, "2", block_size=2)
    assert [i["code"] for i in units["stock_items"]] == ["BX-000001-SN1", "BX-000001-SN2"]
    groups = await env.receive(FLOUR, "5")
    assert groups["stock_items"][0]["code"] == "BX-000002-EG1"
    [lot] = (await env.receive(BOLT, "1"))["stock_items"]
    assert lot["code"] == f"BT-{datetime.now(UTC):%Y%m%d}-001"
