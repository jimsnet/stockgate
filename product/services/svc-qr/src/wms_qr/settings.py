from __future__ import annotations

from wms_common.settings import ServiceSettings

# naming: wms.<service>.<purpose>
CATALOG_GROUP = "wms.qr.catalog-events"
INVENTORY_GROUP = "wms.qr.inventory-events"
WORKFLOW_GROUP = "wms.qr.workflow-events"


class Settings(ServiceSettings):
    service: str = "qr"

    # Keep the code registry, stock positions and open documents current. Off only for API-only test runs.
    consumer_enabled: bool = True
    consumer_max_attempts: int = 5
