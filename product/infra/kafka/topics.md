# Kafka topic catalog

Source of truth for creation: [`topics.txt`](topics.txt) (read by the `kafka-init` job). Auto-create is disabled, so a topic that is not listed does not exist.

Design: [ADR-008](../../../docs/adr/008-kafka-decoupling.md) · events: [06-api-design](../../../docs/design/06-api-design.md).

## Topics

| Topic | Producer | Consumers | Key | Partitions | Retention |
|-------|----------|-----------|-----|-----------|-----------|
| `wms.platform.events` | svc-platform (outbox) | notification, others | tenant/branding id | 3 | 7 d |
| `wms.catalog.events` | svc-catalog (outbox) | inventory and workflow (local copies, groups `wms.inventory.catalog-events`, `wms.workflow.catalog-events`) | record id | 3 | compacted: latest event per record kept for good |
| `wms.inventory.events` | svc-inventory (outbox) | workflow (answers to its posting requests, group `wms.workflow.inventory-events`), catalog (which positions hold stock, group `wms.catalog.inventory-events`), notification | transaction id (rejections: document id; `inventory.position_changed`: `<facility id>:<store id>`) | 6 | 7 d |
| `wms.workflow.events` | svc-workflow (outbox) | inventory (posting requests, group `wms.inventory.workflow-events`), notification | document id (one document's events stay ordered) | 3 | 7 d |
| `wms.commerce.events` | svc-commerce (outbox) | workflow (purchase and customer order copies, fulfilment requests, group `wms.workflow.commerce-events`) | document id | 3 | 7 d |
| `wms.commerce.commands` | svc-commerce (outbox) | svc-commerce e-invoice consumer (group `wms.commerce.commands`) | invoice id | 3 | 3 d |
| `wms.qr.events` | svc-qr (outbox) | inventory, workflow | identity id | 3 | 7 d |
| `wms.notification.commands` | any service (outbox): notification (test e-mail), workflow (approval and QC e-mails) | svc-notification (group `wms.notification.commands`) | aggregate id | 3 | 3 d |
| `wms.dead-letter` | consumers on poison messages | operators | original topic | 1 | 30 d |

## Inventory events

One event per posted transaction (aggregate `transaction`, key = transaction id). The payload is the transaction result: `movements`, created `packs` and `stock_items`, touched `reservations`, plus `document_type` / `document_id`. A QC transaction with both decisions emits `inventory.qc_passed` and `inventory.qc_failed`, each with its own movements.

| `kind` | Event |
|---|---|
| `receipt` | `inventory.stock_received` |
| `qc` | `inventory.qc_passed` and/or `inventory.qc_failed` |
| `consumption` | `inventory.stock_consumed` |
| `adjustment` | `inventory.adjusted` |
| `serialize` | `inventory.units_serialized` |
| `reserve` | `inventory.stock_reserved` |
| `release` | `inventory.reservation_released` |
| `dispatch` | `inventory.stock_dispatched` (QC-passed stock to a customer; recorded with the customer and order) |
| `transfer_out` | `inventory.transfer_shipped` (with `transit`) |
| `transfer_in` | `inventory.transfer_received` |

Events of different transactions on the same SKU are not ordered relative to each other. A consumer that needs current quantities reads them from the inventory API instead of summing events.

## Workflow ⇄ inventory (posting requests)

Workflow documents (receipts, QC inspections, issues, transfers) change stock only through this conversation; neither service calls the other, and no source/destination is hard-coded (tenant **transfer routes** are data).

| Event | Topic | Producer | Reaction |
|-------|-------|----------|----------|
| `workflow.posting_requested` | `wms.workflow.events` | workflow | `{transaction}`: the same body as `POST /transactions` (idempotency key `wf:<document>:<action>:<attempt>`, document reference). Inventory posts it as the envelope's actor, in its own savepoint |
| the transaction's event (table above) | `wms.inventory.events` | inventory | workflow moves the document on (e.g. `posting → posted`, `shipping → in_transit`) |
| `inventory.position_changed` | `wms.inventory.events` | inventory | `{facility_id, store_id, stock_items, in_transit, as_of}` after every posting, per position it touched. Catalog keeps the latest per position and refuses to deactivate a facility or store that holds stock (`FACILITY_HOLDS_STOCK`, `STORE_HOLDS_STOCK`) |
| `inventory.posting_rejected` | `wms.inventory.events` | inventory | `{idempotency_key, kind, document_type, document_id, status, code, detail, extras}`; nothing was posted. Workflow returns the document to its previous status with `last_error` |
| `workflow.document_status_changed` | `wms.workflow.events` | workflow | `{document_type, id, number, status, previous_status}` for notifications |

Workflow applies an answer only when its idempotency key is the one the document is waiting for, so late answers to an earlier attempt and redeliveries change nothing; inventory returns the stored result for a repeated key without posting again.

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
- `notification.notify` on `wms.notification.commands` (workflow): `{template, audience: {roles | users, facility_paths, exclude}, params}`. Templates: `approval_needed`, `qc_waiting`, `outcome_approved`, `outcome_rejected`, `outcome_cancelled`, `qc_failed`; `params` carries `document_type`, `number`, `facility`, `path` (a web page under `/app/`) and template fields (`author`, `actor`, `note`, `lines`, `source_number`, `failed`, `inspected`). The consumer finds the people in Keycloak (client `wms-notification`, `view-users`): the tenant's enabled users with an e-mail who hold one of `roles` (or are named in `users`), can see one of `facility_paths`, and are not in `exclude`. Each gets one mail in their Keycloak language, with the link under `APP_PUBLIC_URL`. A command that finds nobody is logged as `skipped`.

## Consuming (library: `wms_common.consumer`)

- Each consuming service owns an `inbox (consumer, event_id)` table. The handler runs in the same DB transaction as the inbox insert, so a redelivered event is skipped and database effects never apply twice. Offsets are committed only after handling, skipping or dead-lettering.
- Handlers raise `Unprocessable` when retrying cannot help.

## Adding a topic

1. Add a line to `topics.txt` (name, partitions, retention in ms, optional cleanup policy `delete` | `compact`).
2. Add a row above.
3. `docker compose ... run --rm kafka-init` (idempotent; it also applies changed retention and cleanup settings to existing topics).

Broker data lives on the `kafka-data` volume (`KAFKA_LOG_DIRS`), so topics and messages survive a container re-create.
