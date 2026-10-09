"""Tenant resolution and branding queries."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .theme import DEFAULT_THEME, Theme

logger = logging.getLogger(__name__)

TENANT_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")


@dataclass(frozen=True)
class BrandingRecord:
    tenant_id: UUID
    tenant_code: str
    default_locale: str
    default_timezone: str
    country: str
    base_currency: str
    product_name: str
    company_name: str
    logo_object_key: str | None
    favicon_object_key: str | None
    theme: Theme
    default_theme_id: str
    qr_uri_scheme: str
    support_url: str | None
    updated_at: datetime
    version: int


def normalize_host(raw: str | None) -> str | None:
    """First host of a (possibly forwarded) header, lower-cased, port stripped; None if not a hostname."""
    if not raw:
        return None
    host = raw.split(",")[0].strip().lower()
    if host.startswith("["):  # IPv6 literal: not a tenant host
        return None
    host = host.rsplit(":", 1)[0] if ":" in host else host
    return host if _HOST_RE.fullmatch(host) else None


_SELECT = """
    SELECT t.id AS tenant_id, t.code AS tenant_code, t.default_locale, t.default_timezone,
           t.country, t.base_currency,
           b.product_name, b.company_name, b.logo_object_key, b.favicon_object_key,
           b.theme_json, b.default_theme_id, b.qr_uri_scheme, b.support_url, b.updated_at, b.version
    FROM platform.tenants t
    JOIN platform.tenant_branding b ON b.tenant_id = t.id
"""


def _record(row: dict[str, Any]) -> BrandingRecord:
    try:
        theme = Theme.model_validate(row["theme_json"])
    except ValueError:
        # Never let a bad stored theme break every page: fall back and make noise for the admin to fix.
        logger.error("stored theme for tenant %s is invalid; using the default theme", row["tenant_id"])
        theme = DEFAULT_THEME
    return BrandingRecord(
        tenant_id=row["tenant_id"],
        tenant_code=str(row["tenant_code"]),
        default_locale=row["default_locale"],
        default_timezone=row["default_timezone"],
        country=row["country"],
        base_currency=row["base_currency"],
        product_name=row["product_name"],
        company_name=row["company_name"],
        logo_object_key=row["logo_object_key"],
        favicon_object_key=row["favicon_object_key"],
        theme=theme,
        default_theme_id=row["default_theme_id"],
        qr_uri_scheme=row["qr_uri_scheme"],
        support_url=row["support_url"],
        updated_at=row["updated_at"],
        version=row["version"],
    )


async def branding_for_tenant(
    session: AsyncSession, tenant_id: UUID, *, for_update: bool = False
) -> BrandingRecord | None:
    lock = " FOR UPDATE OF b" if for_update else ""
    result = await session.execute(
        text(_SELECT + " WHERE t.id = :tenant_id AND t.status = 'active'" + lock), {"tenant_id": tenant_id}
    )
    row = result.mappings().first()
    return _record(dict(row)) if row else None


async def resolve_public_branding(
    session: AsyncSession, *, tenant_code: str | None, host: str | None
) -> BrandingRecord | None:
    """Public tenant resolution: explicit code, else the request host, else the only active tenant."""
    if tenant_code is not None:
        result = await session.execute(
            text(_SELECT + " WHERE t.code = :code AND t.status = 'active'"), {"code": tenant_code}
        )
        row = result.mappings().first()
        return _record(dict(row)) if row else None

    if host is not None:
        result = await session.execute(
            text(
                _SELECT + " JOIN platform.tenant_hosts h ON h.tenant_id = t.id "
                "WHERE h.host = :host AND t.status = 'active'"
            ),
            {"host": host},
        )
        row = result.mappings().first()
        if row:
            return _record(dict(row))

    # Single-tenant installs: an unmapped host (an IP address, a new DNS alias) still gets the branding.
    result = await session.execute(text(_SELECT + " WHERE t.status = 'active' LIMIT 2"))
    rows = result.mappings().all()
    return _record(dict(rows[0])) if len(rows) == 1 else None
