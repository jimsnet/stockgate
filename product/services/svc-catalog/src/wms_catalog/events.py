"""Outbox events of the catalog: ``catalog.<aggregate>_<verb>`` carrying the full new state."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.outbox import enqueue_event


async def emit(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor: str,
    aggregate: str,
    verb: str,
    snapshot: BaseModel,
    changed: Sequence[str] | None = None,
) -> None:
    """Consumers keep local copies of master data, so each event carries the whole record."""
    payload: dict[str, Any] = snapshot.model_dump(mode="json")
    if changed is not None:
        payload["changed"] = sorted(changed)
    await enqueue_event(
        session,
        domain="catalog",
        tenant_id=tenant_id,
        event_type=f"catalog.{aggregate}_{verb}",
        aggregate_type=aggregate,
        aggregate_id=str(payload["id"]),
        payload=payload,
        actor=actor,
    )
