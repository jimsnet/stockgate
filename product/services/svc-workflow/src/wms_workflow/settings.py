from __future__ import annotations

from wms_common.settings import ServiceSettings

# naming: wms.<service>.<purpose>
CATALOG_GROUP = "wms.workflow.catalog-events"
INVENTORY_GROUP = "wms.workflow.inventory-events"


class Settings(ServiceSettings):
    service: str = "workflow"

    # Keep the local catalog copy current and follow inventory's answers to posting requests. Off only for
    # API-only test runs.
    consumer_enabled: bool = True
    consumer_max_attempts: int = 5
