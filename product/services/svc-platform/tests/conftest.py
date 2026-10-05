"""Integration tests use a throw-away Postgres with the real migrations (wms_common.testing_pg)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from wms_common.testing_pg import migrated_database, truncate

SERVICE_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with migrated_database(SERVICE_ROOT, "platform") as url:
        yield url


@pytest.fixture
def clean_db(pg_url: str) -> str:
    truncate(
        pg_url,
        ["platform.tenant_hosts", "platform.tenant_branding", "platform.tenants", "platform.feature_flags"],
    )
    return pg_url
