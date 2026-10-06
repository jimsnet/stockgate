from __future__ import annotations

from wms_common.settings import ServiceSettings

COMMANDS_TOPIC = "wms.notification.commands"


class Settings(ServiceSettings):
    service: str = "notification"

    # Used in e-mail text until tenant branding is available to the consumer.
    product_name: str = "Warehouse Management"
    mail_timeout_s: float = 10.0
    # Turn the command consumer off (for example when running only the API in a test environment).
    consumer_enabled: bool = True
    consumer_max_attempts: int = 5
