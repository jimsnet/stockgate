"""ASGI entrypoint: ``uvicorn wms_platform.main:create --factory``."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from wms_common.app import create_app
from wms_common.context import AppContext
from wms_common.objectstore import ObjectStoreError, S3ObjectStore, load_s3_config
from wms_common.openbao import OpenBaoError

from . import __version__
from .admin import router as admin_router
from .asset_sweeper import AssetSweeper
from .assets import AssetStore
from .assets import router as assets_router
from .routes import router
from .settings import Settings
from .themes import router as themes_router

logger = logging.getLogger(__name__)


def create(settings: Settings | None = None, *, assets: AssetStore | None = None) -> FastAPI:
    """``assets`` is injectable so tests run without an object store; otherwise it comes from OpenBao."""
    settings = settings or Settings()
    owned: list[S3ObjectStore] = []
    sweeper = AssetSweeper(
        lambda: app.state.assets, settings.asset_sweeper_interval_s, settings.asset_sweeper_min_age_s
    )

    async def on_startup(ctx: AppContext) -> None:
        await _connect_assets(ctx)
        if settings.asset_sweeper_enabled and app.state.assets is not None:
            sweeper.start(ctx)

    async def _connect_assets(ctx: AppContext) -> None:
        if assets is not None or ctx.openbao is None:
            return
        try:
            config = await load_s3_config(ctx.openbao, settings.wms_env)
            store = S3ObjectStore(config)
            app.state.assets = AssetStore(store, config.bucket("branding"))
        except (ObjectStoreError, OpenBaoError, KeyError) as exc:
            # branding still loads; only uploads answer 503 until the configuration is fixed
            logger.error("object store not configured, logo uploads are disabled: %s", exc)
            return
        owned.append(store)

    async def on_shutdown(_ctx: AppContext) -> None:
        await sweeper.stop()
        for store in owned:
            await store.aclose()

    app = create_app(
        settings,
        title="Platform service",
        version=__version__,
        routers=[router, admin_router, themes_router, assets_router],
        on_startup=on_startup,
        on_shutdown=on_shutdown,
    )
    app.state.assets = assets
    return app
