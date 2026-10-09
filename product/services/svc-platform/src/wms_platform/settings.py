from __future__ import annotations

from typing import Annotated
from uuid import UUID

from pydantic import Field, field_validator
from pydantic_settings import NoDecode
from wms_common.settings import ServiceSettings


class Settings(ServiceSettings):
    service: str = "platform"
    asset_sweeper_enabled: bool = True
    asset_sweeper_interval_s: float = 3600.0
    # younger unreferenced images are left alone
    asset_sweeper_min_age_s: float = 600.0


class SeedSettings(Settings):
    """Initial tenant for a fresh install. No brand defaults: the deployment supplies them."""

    default_tenant_id: UUID
    default_tenant_slug: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")
    seed_company_name: str = Field(min_length=1, max_length=200)
    seed_product_name: str = Field(min_length=1, max_length=200)
    seed_qr_uri_scheme: str = Field(pattern=r"^[a-z][a-z0-9+.-]*://$")
    seed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    seed_default_locale: str = "en"
    seed_default_timezone: str = "UTC"
    seed_country: str = Field(default="IN", pattern=r"^[A-Z]{2}$")
    seed_base_currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    seed_support_url: str | None = None

    @field_validator("seed_hosts", mode="before")
    @classmethod
    def _hosts_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [h.strip().lower() for h in value.split(",") if h.strip()]
        return value
