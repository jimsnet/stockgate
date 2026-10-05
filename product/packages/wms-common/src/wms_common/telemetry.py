"""OpenTelemetry setup, fully switchable (ADR-009).

``TELEMETRY_ENABLED=false`` (default): nothing is imported, no exporters, no overhead.
``TELEMETRY_ENABLED=true``: traces + metrics to the OTLP endpoint (otel-collector).
Health probes are excluded from tracing. Attributes never carry secrets or request bodies.
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

from .settings import ServiceSettings

if TYPE_CHECKING:
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)


def setup_telemetry(
    settings: ServiceSettings, app: FastAPI | None = None, engine: AsyncEngine | None = None
) -> bool:
    """Returns True when telemetry was started."""
    if not settings.telemetry_enabled:
        os.environ.setdefault("OTEL_SDK_DISABLED", "true")
        return False

    # Imported lazily so a disabled deployment never loads the SDK.
    from opentelemetry import metrics, trace
    from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create(
        {
            "service.name": settings.service_name,
            "service.namespace": settings.otel_service_namespace,
            "deployment.environment": settings.wms_env,
        }
    )
    endpoint = settings.otel_exporter_otlp_endpoint

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)))
    trace.set_tracer_provider(tracer_provider)

    reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=endpoint, insecure=True))
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))

    if app is not None:
        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz")
    if engine is not None:
        SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)
    HTTPXClientInstrumentor().instrument()

    logger.info("telemetry enabled", extra={"endpoint": endpoint})
    return True
