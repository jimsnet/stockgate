from __future__ import annotations

import re
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import NoDecode
from wms_common.settings import ServiceSettings

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
DEFAULT_SCHEMAS = ["platform", "catalog", "inventory", "workflow", "commerce", "qr", "notification"]


class Settings(ServiceSettings):
    """The worker has no API of its own; these settings tune the outbox relay."""

    service: str = "worker"

    # Schemas whose `outbox` table is relayed. Identifiers are validated: SQL cannot bind them.
    relay_schemas: Annotated[list[str], NoDecode] = Field(default_factory=lambda: list(DEFAULT_SCHEMAS))
    relay_batch_size: int = Field(default=100, ge=1, le=1000)
    relay_poll_interval_s: float = Field(default=0.5, gt=0)
    relay_max_backoff_s: float = Field(default=30.0, gt=0)
    # A row Kafka rejects permanently (too large, unknown topic) is dead-lettered after this many attempts.
    relay_max_attempts: int = Field(default=8, ge=1)
    dead_letter_topic: str = "wms.dead-letter"

    # Published rows are kept for a while (debugging, replay) and then purged.
    purge_after_days: int = Field(default=7, ge=0)
    purge_interval_s: float = Field(default=3600.0, gt=0)

    # /readyz fails when the relay has not cycled recently or the oldest unpublished event is too old.
    ready_max_idle_s: float = Field(default=30.0, gt=0)
    ready_max_lag_s: float = Field(default=300.0, gt=0)

    @field_validator("relay_schemas", mode="before")
    @classmethod
    def _csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("relay_schemas")
    @classmethod
    def _identifiers(cls, value: list[str]) -> list[str]:
        for name in value:
            if not _IDENTIFIER.match(name):
                raise ValueError(f"invalid schema name: {name!r}")
        return value
