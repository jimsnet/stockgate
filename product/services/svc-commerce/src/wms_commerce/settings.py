from __future__ import annotations

from wms_common.settings import ServiceSettings

# naming: wms.<service>.<purpose>
CATALOG_GROUP = "wms.commerce.catalog-events"
PLATFORM_GROUP = "wms.commerce.platform-events"
WORKFLOW_GROUP = "wms.commerce.workflow-events"
COMMANDS_GROUP = "wms.commerce.commands"

WORKFLOW_TOPIC = "wms.workflow.events"
EVENTS_TOPIC = "wms.commerce.events"
COMMANDS_TOPIC = "wms.commerce.commands"


class Settings(ServiceSettings):
    service: str = "commerce"

    # Keep the local catalog and tenant copies current and follow workflow's progress events. Off only for
    # API-only test runs.
    consumer_enabled: bool = True
    consumer_max_attempts: int = 5
    # Talks to the e-invoice portal. Off where no portal may be reached (tests, air-gapped sites).
    einvoice_consumer_enabled: bool = True
    einvoice_timeout_s: float = 20.0
