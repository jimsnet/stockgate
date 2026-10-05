# ADR-009: Toggleable OpenTelemetry

## Status

Accepted (design)

## Context

Customers and on-prem operators need first-class observability, but some sites require telemetry off (air-gap policy, cost, or temporary troubleshooting). Instrumentation must not be a hard runtime dependency.

## Decision

Instrument all services and the Next.js server with **OpenTelemetry** SDKs exporting OTLP to **otel-collector**.

- **Enabled:** Compose/Helm profile `obs` and/or `TELEMETRY_ENABLED=true` (collector + backends deployed).
- **Disabled:** `TELEMETRY_ENABLED=false` and/or `OTEL_SDK_DISABLED=true`; no collector required; health endpoints remain active.
- Span/log attributes must not include secrets or unnecessary PII.

## Consequences

- One instrumentation codebase; behavior gated by config.
- Ops must understand two modes; docs call out verification steps for each.
- When disabled, debugging relies on structured logs and health/metrics-lite only.
