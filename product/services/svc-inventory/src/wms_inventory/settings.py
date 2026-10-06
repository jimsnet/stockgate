from __future__ import annotations

from wms_common.settings import ServiceSettings

# naming: wms.<service>.<purpose>
CATALOG_GROUP = "wms.inventory.catalog-events"


class Settings(ServiceSettings):
    service: str = "inventory"

    # Keeps the local copy of catalog master data current. Off only for API-only test runs.
    consumer_enabled: bool = True
    consumer_max_attempts: int = 5
