"""One-shot seed: creates the initial tenant, branding and host mappings if they do not exist.

    python -m wms_platform.seed

Idempotent and non-destructive: rows that already exist are never overwritten, so branding an admin has
edited survives redeploys.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from typing import Any, cast

from sqlalchemy import CursorResult, Result, text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.jobs import job_database

from .branding import normalize_host
from .locales import SUPPORTED_CODES
from .settings import SeedSettings
from .theme import DEFAULT_THEME

logger = logging.getLogger("wms_platform.seed")


def _affected(result: Result[Any]) -> int:
    return cast("CursorResult[Any]", result).rowcount


async def apply_seed(session: AsyncSession, settings: SeedSettings) -> dict[str, int]:
    if settings.seed_default_locale not in SUPPORTED_CODES:
        raise ValueError(f"SEED_DEFAULT_LOCALE must be one of {sorted(SUPPORTED_CODES)}")
    hosts = [normalize_host(h) for h in settings.seed_hosts]
    if any(h is None for h in hosts):
        raise ValueError("SEED_HOSTS contains an invalid host name")

    created = {"tenant": 0, "branding": 0, "hosts": 0}

    result = await session.execute(
        text(
            """
            INSERT INTO platform.tenants
                (id, code, name, default_locale, default_timezone, country, base_currency)
            VALUES (:id, :code, :name, :locale, :tz, :country, :currency)
            ON CONFLICT (id) DO NOTHING
            """
        ),
        {
            "id": settings.default_tenant_id,
            "code": settings.default_tenant_slug,
            "name": settings.seed_company_name,
            "locale": settings.seed_default_locale,
            "tz": settings.seed_default_timezone,
            "country": settings.seed_country,
            "currency": settings.seed_base_currency,
        },
    )
    created["tenant"] = _affected(result)

    result = await session.execute(
        text(
            """
            INSERT INTO platform.tenant_branding
                (tenant_id, product_name, company_name, theme_json, qr_uri_scheme, support_url)
            VALUES (:id, :product, :company, CAST(:theme AS jsonb), :scheme, :support)
            ON CONFLICT (tenant_id) DO NOTHING
            """
        ),
        {
            "id": settings.default_tenant_id,
            "product": settings.seed_product_name,
            "company": settings.seed_company_name,
            "theme": json.dumps(DEFAULT_THEME.to_json()),
            "scheme": settings.seed_qr_uri_scheme,
            "support": settings.seed_support_url or None,  # compose passes "" when unset
        },
    )
    created["branding"] = _affected(result)

    for host in hosts:
        result = await session.execute(
            text(
                "INSERT INTO platform.tenant_hosts (host, tenant_id) VALUES (:host, :id) "
                "ON CONFLICT (host) DO NOTHING"
            ),
            {"host": host, "id": settings.default_tenant_id},
        )
        created["hosts"] += _affected(result)
    return created


async def main() -> int:
    settings = SeedSettings()  # values come from the environment
    async with job_database(settings) as db, db.session() as session:
        created = await apply_seed(session, settings)
    logger.info("seed complete", extra={"rows_created": created})
    return 0


def run() -> None:
    """Entry point of the one-shot job (``python -c "from wms_platform.seed import run; run()"``).

    Released images contain compiled modules only, which ``python -m`` cannot execute.
    """
    sys.exit(asyncio.run(main()))


if __name__ == "__main__":
    run()
