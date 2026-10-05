# ADR-010: Mailpit or real SMTP transport

## Status

Accepted (design)

## Context

Developers and QA need a safe mail catcher. Production and many staging environments need real SMTP delivery for approvals and notifications.

## Decision

Notification service supports configurable mail transport:

| `MAIL_MODE` | Transport |
|-------------|-----------|
| `mailpit` | SMTP to **`axllent/mailpit`** (UI for captured messages) |
| `smtp` | Real SMTP relay (host/port/TLS/auth from **OpenBao**) |

Same templates and Kafka-triggered notification flow; only the transport adapter changes.

## Consequences

- Compose includes Mailpit for `dev` and any env explicitly set to `mailpit`.
- Prod checklists must verify `MAIL_MODE` is intentional.
- No code fork between “temp mail” and “real mail” products.
