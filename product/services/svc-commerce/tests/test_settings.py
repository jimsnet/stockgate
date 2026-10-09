from __future__ import annotations

from .helpers import Env, ok, problem


async def test_defaults_until_saved(env: Env) -> None:
    body = ok(await env.get("/settings", env.viewer))
    assert body["version"] == 0
    assert body["po_approval_threshold"] == "0"
    assert body["prefixes"]["purchase_order"] == "PO"
    assert body["fiscal_year_start_month"] == 4


async def test_admin_saves_and_others_cannot(env: Env) -> None:
    current = ok(await env.get("/settings"))
    change = {k: v for k, v in current.items() if k not in ("version", "updated_by", "updated_at")}
    change["over_receipt_tolerance_pct"] = "5"
    problem(await env.put("/settings", change, env.purchasing), 403, "ROLE_NOT_ALLOWED")
    saved = ok(await env.put("/settings", change))
    assert saved["version"] == 1
    assert saved["over_receipt_tolerance_pct"] == "5"


async def test_prefixes_must_differ(env: Env) -> None:
    current = ok(await env.get("/settings"))
    change = {k: v for k, v in current.items() if k not in ("version", "updated_by", "updated_at")}
    change["prefixes"] = {**change["prefixes"], "bill": "PO"}
    problem(await env.put("/settings", change), 422, "PREFIX_DUPLICATE")


async def test_profile_follows_platform(env: Env) -> None:
    assert ok(await env.get("/profile", env.viewer))["country"] == "IN"
    await env.event(
        "platform.branding_updated",
        {
            "tenant_code": "acme",
            "version": 3,
            "changed": ["country"],
            "profile": {"company_name": "Acme Gulf", "country": "AE", "base_currency": "AED"},
        },
        actor="admin",
    )
    profile = ok(await env.get("/profile", env.viewer))
    assert (profile["country"], profile["base_currency"], profile["legal_name"]) == ("AE", "AED", "Acme Gulf")
    # an older event never rolls the copy back
    await env.event(
        "platform.branding_updated",
        {
            "tenant_code": "acme",
            "version": 2,
            "changed": [],
            "profile": {"company_name": "Old", "country": "IN", "base_currency": "INR"},
        },
    )
    assert ok(await env.get("/profile", env.viewer))["country"] == "AE"


async def test_acting_users_names_are_kept(env: Env) -> None:
    ok(await env.put("/settings", {"po_approval_threshold": "10"}, env.admin))
    assert ok(await env.get("/people", env.viewer, id=["admin-1", "nobody"])) == {
        "admin-1": "operator@example.com"
    }

    token = env.keys.token(roles=["tenant_admin"], facility_scopes=["*"], sub="admin-1", name="Asha Rao")
    ok(await env.put("/settings", {"po_approval_threshold": "20"}, {"Authorization": f"Bearer {token}"}))
    assert ok(await env.get("/people", env.viewer, id="admin-1")) == {"admin-1": "Asha Rao"}

    problem(await env.get("/people", env.viewer), 422, "VALIDATION_ERROR")
