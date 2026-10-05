# ADR-008: Kafka for service decoupling

## Status

Accepted (design)

## Context

Domain services must remain independently deployable. Synchronous HTTP alone couples availability. A durable event backbone is required for notifications, projections, and integrations.

## Decision

Use **Apache Kafka** as the async decoupling bus.

- Services write a **transactional outbox** in PostgreSQL within the business transaction.
- A relay/worker publishes outbox records to Kafka topics.
- Consumers (notification, workers, future integrations) process events idempotently.

Redis Streams / NATS are **not** the primary product event bus.

## Consequences

- Kafka (KRaft) is a required platform dependency for Release 1 async paths.
- Topic naming, retention, and consumer groups must be documented under `infra/kafka/`.
- Operational complexity increases vs in-process calls; gained durability and scale.
