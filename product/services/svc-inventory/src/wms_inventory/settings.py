from __future__ import annotations

from wms_common.settings import ServiceSettings

# naming: wms.<service>.<purpose>
CATALOG_GROUP = "wms.inventory.catalog-events"
WORKFLOW_GROUP = "wms.inventory.workflow-events"


class Settings(ServiceSettings):
    service: str = "inventory"

    # Keep the local catalog copy current and post what workflow documents request. Off only for API-only
    # test runs.
    consumer_enabled: bool = True
    consumer_max_attempts: int = 5
