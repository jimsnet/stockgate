# ADR-004: Ledger-first inventory accounting

## Status

Accepted (design)

## Context

A legacy reference mutated little durable stock state; FEFO/FIFO and consumption were mostly demos. This product requires an auditable inventory history as a core capability.

## Decision

All quantity changes append **immutable ledger entries** with actor, document reference, and idempotency key. Balance/lot tables are projections updated in the same transaction (or via a single inventory command API).

## Consequences

- Strong auditability and safe retries.
- Slightly more complex write path.
- Compensating entries required for corrections (no silent updates of history).
