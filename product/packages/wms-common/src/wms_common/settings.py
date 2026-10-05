"""Service configuration (12-factor, env driven).

Non-secret bootstrap values come from the environment. Credentials (database, S3, SMTP, OIDC client
secrets) are read from OpenBao at startup using the service's AppRole (see ``secrets.py``).
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _split_csv(value: object) -> object:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class ServiceSettings(BaseSettings):
    """Base settings; each service subclasses it and sets ``service`` (e.g. ``platform``)."""

    model_config = SettingsConfigDict(env_prefix="", extra="ignore", case_sensitive=False)

    # --- identity -------------------------------------------------------------
    service: str = Field(description="Short service name, also the API domain and DB schema, e.g. 'platform'")
    wms_env: str = "dev"
    log_level: str = "INFO"
    error_type_base: str = "urn:wms:error"

    # --- OpenBao ---------------------------------------------------------------
    openbao_addr: str = "http://openbao:8200"
    # Directory containing `role_id` and `secret_id` for this service's AppRole
    approle_dir: str = "/approle"
    openbao_startup_timeout_s: float = 90.0
    # Escape hatch for unit/integration tests and local runs without OpenBao. Never set in deployments.
    database_url: str | None = None

    # --- OIDC / JWT ------------------------------------------------------------
    # The token `iss` depends on the host the browser used, so more than one issuer can be valid.
    oidc_allowed_issuers: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # JWKS is fetched over the internal network, independent of the public issuer URL
    oidc_jwks_url: str = "http://keycloak:8080/auth/realms/wms/protocol/openid-connect/certs"
    oidc_audience: str = "wms-api"
    oidc_jwks_ttl_s: float = 600.0
    oidc_jwks_min_refresh_s: float = 30.0
    oidc_leeway_s: float = 10.0

    # --- telemetry -------------------------------------------------------------
    telemetry_enabled: bool = False
    otel_exporter_otlp_endpoint: str = "http://otel-collector:4317"
    otel_service_namespace: str = "wms"

    # --- messaging -------------------------------------------------------------
    kafka_bootstrap_servers: str = "kafka:9092"

    @field_validator("oidc_allowed_issuers", mode="before")
    @classmethod
    def _issuers_csv(cls, value: object) -> object:
        return _split_csv(value)

    @property
    def service_name(self) -> str:
        return f"svc-{self.service}"

    @property
    def api_prefix(self) -> str:
        return f"/api/{self.service}/v1"
