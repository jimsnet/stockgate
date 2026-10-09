from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from wms_common.errors import ProblemError
from wms_common.testing import TENANT

from wms_platform import admin
from wms_platform.asset_sweeper import AssetSweeper
from wms_platform.assets import AssetStore

from .conftest import BUCKET, Env
from .test_branding_admin import BRANDING, png, upload_headers


def _age(env: Env, key: str, hours: float) -> None:
    env.store.modified[(BUCKET, key)] = datetime.now(UTC) - timedelta(hours=hours)


async def test_only_old_unreferenced_branding_images_are_removed(env: Env) -> None:
    await env.seed()
    first = await env.client.put(f"{BRANDING}/assets/logo", headers=upload_headers(env), content=png())
    assert first.status_code == 200
    [(_, current)] = env.store.objects
    stale = f"tenants/{TENANT}/logo-{'a' * 32}.png"
    fresh = f"tenants/{TENANT}/favicon-{'b' * 32}.png"
    foreign = f"tenants/{TENANT}/notes.txt"
    for key in (stale, fresh, foreign):
        await env.store.put(BUCKET, key, b"x", "image/png")
    for key in (current, stale, foreign):
        _age(env, key, 2)

    sweeper = AssetSweeper(lambda: AssetStore(env.store, BUCKET), min_age_s=3600)
    assert await sweeper.run_once(env.db) == 1
    assert {key for _, key in env.store.objects} == {current, fresh, foreign}
    assert await sweeper.run_once(env.db) == 0
    await sweeper.probe()


async def test_a_round_without_an_object_store_does_nothing(env: Env) -> None:
    sweeper = AssetSweeper(lambda: None)
    assert await sweeper.run_once(env.db) == 0


async def test_an_upload_that_cannot_be_saved_removes_its_image(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    await env.seed()

    async def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise ProblemError("Simulated save failure", status=409, code="SIMULATED")

    monkeypatch.setattr(admin, "save_branding", refuse)
    response = await env.client.put(f"{BRANDING}/assets/logo", headers=upload_headers(env), content=png())
    assert response.status_code == 409
    assert env.store.objects == {}
