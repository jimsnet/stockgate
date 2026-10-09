from __future__ import annotations

from wms_common.settings import ServiceSettings


class Settings(ServiceSettings):
    service: str = "catalog"

    # Keep the copy of which positions hold stock current (inventory events). Off only for API-only tests.
    consumer_enabled: bool = True
    consumer_max_attempts: int = 5
