"""Facilities against a real PostgreSQL: hierarchy rules, paths, scopes, moves, concurrency."""

from __future__ import annotations

from typing import Any

from helpers import OTHER_TENANT, Env


async def make(
    env: Env, code: str, type_: str, parent: dict[str, Any] | None = None, **extra: Any
) -> dict[str, Any]:
    body = {"code": code, "name": f"{code} name", "type": type_, **extra}
    if parent is not None:
        body["parent_id"] = parent["id"]
    response = await env.post("/facilities", body)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_paths_follow_the_hierarchy_and_codes_are_upper_cased(env: Env) -> None:
    wh = await make(env, "wh-01", "warehouse")
    zone = await make(env, "a", "zone", wh)
    rack = await make(env, "R3", "rack", zone)
    assert (wh["code"], wh["path"]) == ("WH-01", "WH-01")
    assert rack["path"] == "WH-01.A.R3"
    assert rack["status"] == "active" and rack["version"] == 1

    response = await env.client.get(f"/api/catalog/v1/facilities/{rack['id']}", headers=env.admin)
    assert response.status_code == 200
    assert response.headers["etag"] == '"1"'

    picked = (await env.get("/facilities", id=[wh["id"], rack["id"]])).json()
    assert [f["code"] for f in picked["items"]] == ["WH-01", "R3"]


async def test_create_reports_location_and_announces_the_facility(env: Env) -> None:
    response = await env.post("/facilities", {"code": "WH-01", "name": "Main", "type": "warehouse"})
    assert response.headers["location"].endswith(f"/facilities/{response.json()['id']}")
    events = await env.scalar(
        "SELECT count(*) FROM catalog.outbox "
        "WHERE event_type = 'catalog.facility_created' AND topic = 'wms.catalog.events'"
    )
    assert events == 1


async def test_codes_are_unique_per_tenant_case_insensitively(env: Env) -> None:
    await make(env, "WH-01", "warehouse")
    response = await env.post("/facilities", {"code": "wh-01", "name": "Dup", "type": "warehouse"})
    assert response.status_code == 409
    assert response.json()["code"] == "FACILITY_CODE_TAKEN"
    other = env.auth(["tenant_admin"], tenant_id=OTHER_TENANT)
    assert (
        await env.post("/facilities", {"code": "WH-01", "name": "Theirs", "type": "warehouse"}, other)
    ).status_code == 201


async def test_rejects_codes_with_dots_and_unknown_fields(env: Env) -> None:
    assert (
        await env.post("/facilities", {"code": "WH.01", "name": "x", "type": "warehouse"})
    ).status_code == 422
    response = await env.post("/facilities", {"code": "WH-01", "name": "x", "type": "warehouse", "path": "X"})
    assert response.status_code == 422


async def test_child_must_be_deeper_than_parent_but_levels_may_be_skipped(env: Env) -> None:
    wh = await make(env, "WH-01", "warehouse")
    await make(env, "B1", "bin", wh)
    response = await env.post(
        "/facilities", {"code": "S1", "name": "x", "type": "site", "parent_id": wh["id"]}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_PARENT_TYPE"


async def test_time_zone_must_be_a_real_iana_zone(env: Env) -> None:
    ok = await make(env, "WH-01", "warehouse", timezone="Asia/Kolkata")
    assert ok["timezone"] == "Asia/Kolkata"
    response = await env.post(
        "/facilities", {"code": "WH-02", "name": "x", "type": "warehouse", "timezone": "Mars/Base"}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_TIMEZONE"


async def test_parent_from_another_tenant_is_not_found(env: Env) -> None:
    other = env.auth(["tenant_admin"], tenant_id=OTHER_TENANT)
    theirs = (
        await env.post("/facilities", {"code": "WH-09", "name": "x", "type": "warehouse"}, other)
    ).json()
    response = await env.post(
        "/facilities", {"code": "Z1", "name": "x", "type": "zone", "parent_id": theirs["id"]}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "PARENT_NOT_FOUND"
    assert (await env.get(f"/facilities/{theirs['id']}")).status_code == 404


async def test_reads_are_limited_to_the_callers_scopes(env: Env) -> None:
    wh1 = await make(env, "WH-01", "warehouse")
    await make(env, "A", "zone", wh1)
    wh2 = await make(env, "WH-02", "warehouse")
    await make(env, "WH-01X", "warehouse")  # prefix lookalike must not leak into WH-01.*

    operator = env.auth(["operator"], ["WH-01.*"])
    listing = (await env.get("/facilities", operator)).json()
    assert [f["path"] for f in listing["items"]] == ["WH-01", "WH-01.A"]
    assert listing["total"] == 2

    tree = (await env.get("/facilities/tree", operator)).json()
    assert [(n["code"], [c["code"] for c in n["children"]]) for n in tree] == [("WH-01", ["A"])]

    zone_only = (await env.get("/facilities/tree", env.auth(["viewer"], ["WH-01.A"]))).json()
    assert [n["path"] for n in zone_only] == ["WH-01.A"]  # parent hidden, node shown as a root

    response = await env.get(f"/facilities/{wh2['id']}", operator)
    assert response.status_code == 403
    assert response.json()["code"] == "FACILITY_OUT_OF_SCOPE"
    assert (await env.get("/facilities", env.auth(["viewer"], []))).json()["total"] == 0


async def test_writes_need_admin_role_and_scope(env: Env) -> None:
    wh1 = await make(env, "WH-01", "warehouse")
    wh2 = await make(env, "WH-02", "warehouse")
    body = {"code": "A", "name": "x", "type": "zone", "parent_id": wh1["id"]}
    response = await env.post("/facilities", body, env.auth(["supervisor"]))
    assert response.status_code == 403
    assert response.json()["code"] == "ROLE_NOT_ALLOWED"

    scoped_admin = env.auth(["tenant_admin"], ["WH-01.*"])
    assert (await env.post("/facilities", body, scoped_admin)).status_code == 201
    other = await env.post("/facilities", {**body, "code": "B", "parent_id": wh2["id"]}, scoped_admin)
    assert other.status_code == 403
    root = await env.post("/facilities", {"code": "WH-03", "name": "x", "type": "warehouse"}, scoped_admin)
    assert root.status_code == 403


async def test_move_rewrites_descendant_paths_and_announces_them(env: Env) -> None:
    wh = await make(env, "WH-01", "warehouse")
    zone_a = await make(env, "A", "zone", wh)
    zone_b = await make(env, "B", "zone", wh)
    rack = await make(env, "R3", "rack", zone_a)
    bin_ = await make(env, "BIN-7", "bin", rack)

    response = await env.patch(f"/facilities/{rack['id']}", {"parent_id": zone_b["id"]})
    assert response.status_code == 200, response.text
    assert response.json()["path"] == "WH-01.B.R3"
    assert response.json()["version"] == 2
    moved_bin = (await env.get(f"/facilities/{bin_['id']}")).json()
    assert moved_bin["path"] == "WH-01.B.R3.BIN-7"
    path_events = await env.scalar(
        "SELECT count(*) FROM catalog.outbox WHERE event_type = 'catalog.facility_updated' "
        "AND payload -> 'payload' -> 'changed' ? 'path'"
    )
    assert path_events == 2


async def test_move_into_own_subtree_is_refused(env: Env) -> None:
    wh = await make(env, "WH-01", "warehouse")
    zone = await make(env, "A", "zone", wh)
    rack = await make(env, "R1", "rack", zone)
    response = await env.patch(f"/facilities/{zone['id']}", {"parent_id": rack["id"]})
    assert response.status_code in (409, 422)
    assert response.json()["code"] in ("FACILITY_CYCLE", "INVALID_PARENT_TYPE")

    site = await make(env, "S1", "site")
    await env.patch(f"/facilities/{wh['id']}", {"parent_id": site["id"]})
    response = await env.patch(f"/facilities/{site['id']}", {"parent_id": zone["id"]})
    assert response.json()["code"] in ("FACILITY_CYCLE", "INVALID_PARENT_TYPE")


async def test_retype_must_keep_children_deeper(env: Env) -> None:
    wh = await make(env, "WH-01", "warehouse")
    zone = await make(env, "A", "zone", wh)
    await make(env, "R1", "rack", zone)
    response = await env.patch(f"/facilities/{zone['id']}", {"type": "rack"})
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_FACILITY_TYPE"
    assert (await env.patch(f"/facilities/{zone['id']}", {"type": "site"})).json()[
        "code"
    ] == "INVALID_PARENT_TYPE"


async def test_deactivation_goes_bottom_up_and_reactivation_top_down(env: Env) -> None:
    wh = await make(env, "WH-01", "warehouse")
    zone = await make(env, "A", "zone", wh)
    response = await env.patch(f"/facilities/{wh['id']}", {"status": "inactive"})
    assert response.status_code == 409
    assert response.json()["code"] == "FACILITY_HAS_ACTIVE_CHILDREN"

    assert (await env.patch(f"/facilities/{zone['id']}", {"status": "inactive"})).status_code == 200
    assert (await env.patch(f"/facilities/{wh['id']}", {"status": "inactive"})).status_code == 200
    response = await env.patch(f"/facilities/{zone['id']}", {"status": "active"})
    assert response.json()["code"] == "PARENT_INACTIVE"
    child = await env.post("/facilities", {"code": "B", "name": "x", "type": "zone", "parent_id": wh["id"]})
    assert child.json()["code"] == "PARENT_INACTIVE"

    active = (await env.get("/facilities", status="active")).json()
    assert active["total"] == 0


async def test_if_match_protects_against_lost_updates(env: Env) -> None:
    wh = await make(env, "WH-01", "warehouse")
    first = await env.patch(f"/facilities/{wh['id']}", {"name": "Renamed"}, **{"If-Match": '"1"'})
    assert first.status_code == 200
    assert first.headers["etag"] == '"2"'
    stale = await env.patch(f"/facilities/{wh['id']}", {"name": "Again"}, **{"If-Match": '"1"'})
    assert stale.status_code == 412
    assert stale.json()["code"] == "VERSION_MISMATCH"
    assert (
        await env.patch(f"/facilities/{wh['id']}", {"name": "x"}, **{"If-Match": "nonsense"})
    ).status_code == 400


async def test_patch_without_changes_keeps_the_version_and_null_name_is_refused(env: Env) -> None:
    wh = await make(env, "WH-01", "warehouse")
    same = await env.patch(f"/facilities/{wh['id']}", {"name": wh["name"]})
    assert same.json()["version"] == 1
    response = await env.patch(f"/facilities/{wh['id']}", {"name": None})
    assert response.status_code == 422
    assert response.json()["code"] == "NULL_NOT_ALLOWED"
    assert (await env.patch(f"/facilities/{wh['id']}", {"code": "NEW"})).status_code == 422
