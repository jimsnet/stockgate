"""Stores, store kinds, departments and the per-tenant defaults against a real PostgreSQL."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

from helpers import OTHER_TENANT, Env
from sqlalchemy import text

from wms_catalog.defaults import UOMS, ensure_defaults


async def store(env: Env, code: str, **extra: Any) -> dict[str, Any]:
    response = await env.post(
        "/stores", {"code": code, "name": f"{code} store", "kind_code": "storehouse", **extra}
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_first_use_creates_the_default_store_kinds_and_units_once(env: Env) -> None:
    stores = (await env.get("/stores", env.auth(["viewer"]))).json()
    assert [(s["code"], s["is_default"], s["allocatable"]) for s in stores["items"]] == [("MAIN", True, True)]
    kinds = {k["code"]: k["default_allocatable"] for k in (await env.get("/store-kinds")).json()["items"]}
    assert kinds["archive"] is False and kinds["storehouse"] is True
    assert (await env.get("/uoms")).json()["total"] == len(UOMS)

    await env.get("/stores")
    assert await env.scalar("SELECT count(*) FROM catalog.stores") == 1
    seeded = await env.scalar("SELECT count(*) FROM catalog.outbox WHERE payload ->> 'actor' = 'system'")
    assert seeded == 1 + len(UOMS) + 5


async def test_concurrent_first_use_seeds_exactly_once(env: Env) -> None:
    async def first_use() -> bool:
        async with env.db.session() as session:
            return await ensure_defaults(session, UUID(OTHER_TENANT))

    results = await asyncio.gather(*(first_use() for _ in range(5)))
    assert results.count(True) == 1
    async with env.db.session() as session:
        count = (await session.execute(text("SELECT count(*) FROM catalog.stores"))).scalar_one()
    assert count == 1


async def test_tenants_only_see_their_own_stores(env: Env) -> None:
    await store(env, "PROD")
    other = env.auth(["tenant_admin"], tenant_id=OTHER_TENANT)
    codes = [s["code"] for s in (await env.get("/stores", other)).json()["items"]]
    assert codes == ["MAIN"]


async def test_operators_read_but_cannot_configure(env: Env) -> None:
    operator = env.auth(["operator"], ["WH-01.*"])
    assert (await env.get("/stores", operator)).status_code == 200
    response = await env.post("/stores", {"code": "X", "name": "x", "kind_code": "storehouse"}, operator)
    assert response.status_code == 403
    assert (await env.get("/stores", env.auth(["unknown_role"]))).status_code == 403


async def test_store_allocatable_defaults_from_its_kind(env: Env) -> None:
    archived = await store(env, "ARCH", kind_code="archive")
    assert archived["allocatable"] is False
    forced = await store(env, "ARCH2", kind_code="archive", allocatable=True)
    assert forced["allocatable"] is True
    response = await env.post("/stores", {"code": "X", "name": "x", "kind_code": "nope"})
    assert response.json()["code"] == "STORE_KIND_NOT_FOUND"


async def test_store_department_link(env: Env) -> None:
    dept = (await env.post("/departments", {"code": "fin", "name": "Finance"})).json()
    assert dept["code"] == "FIN"
    linked = await store(env, "FIN-STORE", department_id=dept["id"])
    assert linked["department_id"] == dept["id"]

    response = await env.patch(f"/departments/{dept['id']}", {"status": "inactive"})
    assert response.json()["code"] == "DEPARTMENT_IN_USE"
    unlinked = await env.patch(f"/stores/{linked['id']}", {"department_id": None})
    assert unlinked.json()["department_id"] is None
    assert (await env.patch(f"/departments/{dept['id']}", {"status": "inactive"})).status_code == 200
    response = await env.patch(f"/stores/{linked['id']}", {"department_id": dept["id"]})
    assert response.json()["code"] == "DEPARTMENT_INACTIVE"
    filtered = (await env.get("/stores", department_id=dept["id"])).json()
    assert filtered["total"] == 0


async def test_default_store_rules(env: Env) -> None:
    main = (await env.get("/stores")).json()["items"][0]
    response = await env.patch(f"/stores/{main['id']}", {"status": "inactive"})
    assert response.json()["code"] == "DEFAULT_STORE_REQUIRED"
    assert (await env.patch(f"/stores/{main['id']}", {"allocatable": False})).json()[
        "code"
    ] == "DEFAULT_STORE_REQUIRED"

    archive = await store(env, "ARCH", kind_code="archive")
    response = await env.patch(f"/stores/{archive['id']}", {"is_default": True})
    assert response.json()["code"] == "STORE_NOT_ELIGIBLE_AS_DEFAULT"

    prod = await store(env, "PROD")
    switched = await env.patch(f"/stores/{prod['id']}", {"is_default": True})
    assert switched.status_code == 200 and switched.json()["is_default"] is True
    old = (await env.get(f"/stores/{main['id']}")).json()
    assert old["is_default"] is False and old["version"] == 2
    assert (await env.patch(f"/stores/{main['id']}", {"status": "inactive"})).status_code == 200
    assert (await env.patch(f"/stores/{prod['id']}", {"is_default": False})).status_code == 422


async def test_store_kind_lifecycle(env: Env) -> None:
    created = await env.post(
        "/store-kinds", {"code": "quarantine", "name": "Quarantine", "default_allocatable": False}
    )
    assert created.status_code == 201
    assert (await env.post("/store-kinds", {"code": "Quarantine", "name": "x"})).status_code == 422
    assert (await env.post("/store-kinds", {"code": "quarantine", "name": "x"})).json()[
        "code"
    ] == "STORE_KIND_CODE_TAKEN"
    q = await store(env, "Q1", kind_code="quarantine")
    response = await env.patch(f"/store-kinds/{created.json()['id']}", {"status": "inactive"})
    assert response.json()["code"] == "STORE_KIND_IN_USE"
    await env.patch(f"/stores/{q['id']}", {"status": "inactive"})
    assert (
        await env.patch(f"/store-kinds/{created.json()['id']}", {"status": "inactive"})
    ).status_code == 200
    response = await env.post("/stores", {"code": "Q2", "name": "x", "kind_code": "quarantine"})
    assert response.json()["code"] == "STORE_KIND_INACTIVE"


async def test_store_codes_are_unique_and_searchable(env: Env) -> None:
    await store(env, "PROD-FLOOR", kind_code="production_floor")
    assert (
        await env.post("/stores", {"code": "prod-floor", "name": "x", "kind_code": "storehouse"})
    ).status_code == 409
    found = (await env.get("/stores", q="floor")).json()
    assert [s["code"] for s in found["items"]] == ["PROD-FLOOR"]
    assert (await env.get("/stores", q="%")).json()["total"] == 0
    assert (await env.get("/stores", kind_code="production_floor")).json()["total"] == 1


async def test_stores_by_id_include_inactive_ones(env: Env) -> None:
    a, b = await store(env, "S-A"), await store(env, "S-B")
    await store(env, "S-C")
    off = await env.patch(f"/stores/{b['id']}", {"status": "inactive"})
    assert off.status_code == 200, off.text
    found = (await env.get("/stores", id=[a["id"], b["id"]])).json()
    assert sorted(s["code"] for s in found["items"]) == ["S-A", "S-B"]
    assert (await env.get("/stores", id=["not-a-uuid"])).status_code == 422
