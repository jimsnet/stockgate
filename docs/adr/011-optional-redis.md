# ADR-011: Redis only when necessary

## Status

Accepted (design)

## Context

Redis is useful for caching and rate-limit backing stores, but duplicating Kafka or Postgres responsibilities adds ops cost. The product already requires Kafka for decoupling and Postgres for state.

## Decision

**Redis is optional** (`REDIS_ENABLED`, Compose profile `redis`).

Allowed uses:

- Hot read cache (e.g. bootstrap branding)
- Gateway/API rate-limit store

Not used as:

- Primary domain event bus (Kafka)
- Source of truth for inventory
- Required dependency for core stock commands

If Redis is disabled, features degrade gracefully (no cache) or use in-memory/gateway local rate limits suitable for small deployments.

## Consequences

- Smaller default footprint for constrained on-prem sites.
- Teams must justify enabling Redis in capacity/design reviews.
