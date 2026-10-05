# ADR-006: Independent domain services (product architecture)

## Status

Accepted (design) — **supersedes** earlier “MVP consolidation” framing

## Context

An early draft proposed merging catalog/QR into fewer processes to reduce ops cost before “value was proven.” That framing fits a prototype. This product must be operable, scalable, and owned by clear domain boundaries from Release 1.

## Decision

Ship **separate deployables** for platform, catalog, inventory, workflow, and QR (plus web, worker, and infra). Each service:

- Owns its schema/migrations
- Publishes OpenAPI
- Exposes live/ready health endpoints
- Enforces tenant + authZ independently
- Can be versioned and scaled on its own

Shared libraries (auth middleware, problem+json, telemetry) are allowed; shared writable databases across domains are not.

## Consequences

- Higher baseline Compose/K8s service count (accepted for product grade).
- Clearer team ownership and failure isolation.
- Cross-domain workflows use inventory command APIs and outbox events—not cross-table joins.
- Local `dev` profile may use lighter replicas/resources but **must not** collapse domain boundaries in code.
