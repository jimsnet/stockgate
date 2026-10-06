"""Theme library: presets, saved themes, the organisation default and who may change what."""

from __future__ import annotations

from typing import Any

from wms_platform.theme import DEFAULT_THEME

from .conftest import Env

THEMES = "/api/platform/v1/themes"
BOOTSTRAP = "/api/platform/v1/bootstrap"
LOCAL = {"X-Forwarded-Host": "localhost"}


def tokens(**color: str) -> dict[str, Any]:
    theme = DEFAULT_THEME.to_json()
    theme["color"] = {**theme["color"], **color}  # type: ignore[dict-item]
    return theme


def operator(env: Env) -> dict[str, str]:
    return {"Authorization": f"Bearer {env.keys.token(roles=['operator'])}"}


async def test_everyone_sees_the_presets_and_the_default(env: Env) -> None:
    await env.seed()
    listed = (await env.client.get(THEMES, headers=operator(env))).json()
    assert listed["default_theme_id"] == "light"
    assert [(t["id"], t["preset"]) for t in listed["items"]] == [
        ("light", True),
        ("dark", True),
        ("contrast", True),
    ]
    assert listed["items"][1]["theme"]["mode"] == "dark"


async def test_admin_saves_edits_and_makes_a_theme_the_default(env: Env) -> None:
    await env.seed()
    created = await env.client.post(
        THEMES, headers=env.admin(), json={"name": " Night shift ", "theme": tokens(primary="#123456")}
    )
    assert created.status_code == 201, created.text
    theme = created.json()
    assert (theme["name"], theme["preset"], theme["version"], created.headers["etag"]) == (
        "Night shift",
        False,
        1,
        '"1"',
    )

    duplicate = await env.client.post(
        THEMES, headers=env.admin(), json={"name": "night SHIFT", "theme": tokens()}
    )
    assert duplicate.json()["code"] == "DUPLICATE_NAME"

    made_default = await env.client.put(
        f"{THEMES}/default", headers=env.admin(), json={"theme_id": theme["id"]}
    )
    assert made_default.json()["default_theme_id"] == theme["id"]
    public = (await env.client.get(BOOTSTRAP, headers=LOCAL)).json()
    assert public["branding"]["theme"]["color"]["primary"] == "#123456"
    assert public["branding"]["default_theme_id"] == theme["id"]

    # editing the default theme changes what everybody sees, including the sign-in page
    edited = await env.client.put(
        f"{THEMES}/{theme['id']}",
        headers={**env.admin(), "If-Match": '"1"'},
        json={"name": "Night shift", "theme": tokens(primary="#654321")},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == 2
    public = (await env.client.get(BOOTSTRAP, headers=LOCAL)).json()
    assert public["branding"]["theme"]["color"]["primary"] == "#654321"
    stale = await env.client.put(
        f"{THEMES}/{theme['id']}",
        headers={**env.admin(), "If-Match": '"1"'},
        json={"name": "x", "theme": tokens()},
    )
    assert stale.status_code == 412

    refused = await env.client.delete(f"{THEMES}/{theme['id']}", headers=env.admin())
    assert refused.json()["code"] == "THEME_IS_DEFAULT"
    await env.client.put(f"{THEMES}/default", headers=env.admin(), json={"theme_id": "dark"})
    assert (await env.client.get(BOOTSTRAP, headers=LOCAL)).json()["branding"]["theme"]["mode"] == "dark"
    assert (await env.client.delete(f"{THEMES}/{theme['id']}", headers=env.admin())).status_code == 204
    events = await env.rows("SELECT payload FROM platform.outbox ORDER BY occurred_at")
    assert [e["payload"]["payload"]["changed"] for e in events] == [["theme"], ["theme"], ["theme"]]


async def test_presets_are_read_only_and_tokens_are_validated(env: Env) -> None:
    await env.seed()
    assert (
        await env.client.put(f"{THEMES}/dark", headers=env.admin(), json={"name": "Dark", "theme": tokens()})
    ).json()["code"] == "PRESET_READ_ONLY"
    assert (await env.client.delete(f"{THEMES}/light", headers=env.admin())).json()[
        "code"
    ] == "PRESET_READ_ONLY"
    sneaky = tokens(primary="red; background: url(https://evil.example)")
    assert (
        await env.client.post(THEMES, headers=env.admin(), json={"name": "Bad", "theme": sneaky})
    ).status_code == 422
    partial = {"name": "Half", "theme": {"mode": "dark"}}
    assert (await env.client.post(THEMES, headers=env.admin(), json=partial)).status_code == 422
    unknown = await env.client.put(f"{THEMES}/default", headers=env.admin(), json={"theme_id": "neon"})
    assert unknown.json()["code"] == "THEME_NOT_FOUND"


async def test_only_admins_change_themes(env: Env) -> None:
    await env.seed()
    body = {"name": "Mine", "theme": tokens()}
    assert (await env.client.post(THEMES, headers=operator(env), json=body)).status_code == 403
    assert (
        await env.client.put(f"{THEMES}/default", headers=operator(env), json={"theme_id": "dark"})
    ).status_code == 403
