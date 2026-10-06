# Kafka topic catalog

Source of truth for creation: [`topics.txt`](topics.txt) (read by the `kafka-init` job). Auto-create is disabled, so a topic that is not listed does not exist.

Design: [ADR-008](../../../docs/adr/008-kafka-decoupling.md) · events: [06-api-design](../../../docs/design/06-api-design.md).

## Topics

| Topic | Producer | Consumers | Key | Partitions | Retention |
|-------|----------|-----------|-----|-----------|-----------|
| `wms.platform.events` | svc-platform (outbox) | notification, others | tenant/branding id | 3 | 7 d |
| `wms.catalog.events` | svc-catalog (outbox) | inventory (read models) | sku id | 3 | 7 d |
| `wms.inventory.events` | svc-inventory (outbox) | workflow, notification | sku id + facility id | 6 | 7 d |
| `wms.workflow.events` | svc-workflow (outbox) | inventory (posts transfer legs), notification | document id (transfer id keeps its events ordered) | 3 | 7 d |
| `wms.qr.events` | svc-qr (outbox) | inventory, workflow | identity id | 3 | 7 d |
| `wms.notification.commands` | any service (outbox) | svc-notification (group `wms.notification.commands`) | aggregate id | 3 | 3 d |
| `wms.dead-letter` | consumers on poison messages | operators | original topic | 1 | 30 d |

## Transfer events (planned, P2-F04)

Transfers are a conversation between workflow and inventory over Kafka; neither calls the other directly and no source/destination is hard-coded (tenant **transfer routes** are data).

| Event | Topic | Producer | Reaction |
|-------|-------|----------|----------|
| `workflow.transfer_ship_requested` | `wms.workflow.events` | workflow | inventory checks availability, posts `transfer_out` |
| `inventory.transfer_shipped` / `inventory.transfer_rejected` | `wms.inventory.events` | inventory | workflow moves to `in_transit` / `failed` |
| `workflow.transfer_receive_requested` | `wms.workflow.events` | workflow | inventory posts `transfer_in` |
| `inventory.transfer_received` | `wms.inventory.events` | inventory | workflow marks `received` |

## Conventions

- **Outbox only.** Services write events to their own outbox table in the same DB transaction as the state change; the worker publishes to Kafka. No service produces directly from request handlers.
- **At-least-once.** Consumers must be idempotent (event id is the idempotency key).
- **Envelope:** `event_id`, `event_type`, `occurred_at`, `tenant_id`, `actor`, `schema_version`, `payload`.
- **Ordering:** keyed by aggregate so per-aggregate order holds; no cross-aggregate ordering is promised.
- **Consumer groups:** `wms.<service>.<purpose>`, e.g. `wms.notification.inventory-events`.
- **Failures:** after bounded retries, publish the original message plus error context to `wms.dead-letter` and alert.
- **Schema changes:** additive only within a `schema_version`; breaking changes get a new event type version.

## Commands

- `notification.send_email` on `wms.notification.commands`: `{to: [address] (1-20), template, locale (en|hi|ar), params}`. Templates live in `svc-notification` (`test_email` today). The consumer sends over SMTP (Mailpit in dev; credentials from OpenBao `smtp`), and writes a row to `notification.deliveries` (`sent`, or `failed` once dead-lettered). An invalid command is dead-lettered immediately, a failing one after 5 attempts.

## Consuming (library: `wms_common.consumer`)

- Each consuming service owns an `inbox (consumer, event_id)` table. The handler runs in the same DB transaction as the inbox insert, so a redelivered event is skipped and database effects never apply twice. Offsets are committed only after handling, skipping or dead-lettering.
- Handlers raise `Unprocessable` when retrying cannot help.

## Adding a topic

1. Add a line to `topics.txt`.
2. Add a row above.
3. `docker compose ... run --rm kafka-init` (idempotent).
