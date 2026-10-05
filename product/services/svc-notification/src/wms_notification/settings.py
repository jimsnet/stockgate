from __future__ import annotations

from wms_common.settings import ServiceSettings


class Settings(ServiceSettings):
    service: str = "notification"
