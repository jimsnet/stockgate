# ADR-001: PostgreSQL as system of record

## Status

Accepted (design)

## Context

The legacy reference documented PostgreSQL/Supabase but implemented MySQL via Drizzle. Dual dialect creates migration and ops risk.

## Decision

Use **PostgreSQL 16+** exclusively for transactional data across all services.

## Consequences

- Single operational skill set and backup story.
- Enables JSONB, CITEXT, RLS options, rich indexing for FEFO/FIFO.
- Legacy MySQL migrations are not reused; schema is designed for PostgreSQL product requirements.
