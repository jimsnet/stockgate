"""The names of the users who act in workflow, taken from their tokens (see migration 0011)."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal


def display_name(principal: Principal) -> str | None:
    name = str(principal.claims.get("name") or principal.username or "").strip()[:200]
    return name or None


async def remember(session: AsyncSession, principal: Principal) -> None:
    """Keep the acting user's current name; a no-op when the token carries none."""
    name = display_name(principal)
    if name is None:
        return
    await session.execute(
        text(
            "INSERT INTO workflow.people (tenant_id, user_id, name) VALUES (:t, :u, :n) "
            "ON CONFLICT (tenant_id, user_id) DO UPDATE SET name = EXCLUDED.name, updated_at = now() "
            "WHERE workflow.people.name IS DISTINCT FROM EXCLUDED.name"
        ),
        {"t": principal.tenant_id, "u": principal.user_id, "n": name},
    )
