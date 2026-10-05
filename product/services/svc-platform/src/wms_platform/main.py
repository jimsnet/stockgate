"""ASGI entrypoint: ``uvicorn wms_platform.main:create --factory``."""

from __future__ import annotations

from fastapi import FastAPI
from wms_common.app import create_app

from . import __version__
from .routes import router
from .settings import Settings


def create(settings: Settings | None = None) -> FastAPI:
    return create_app(
        settings or Settings(),
        title="Platform service",
        version=__version__,
        routers=[router],
    )
