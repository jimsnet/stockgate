# ADR-007: OpenBao as secret store

## Status

Accepted (design)

## Context

Product deployments (cloud and on-prem) need a portable, open-source secret manager for database credentials, SMTP, object-storage keys, OIDC client secrets, and encryption keys. Plain compose `.env` files are insufficient for production.

## Decision

Use **OpenBao** (`openbao/openbao`) as the system secret store.

- Services obtain secrets at runtime (AppRole, Kubernetes auth, or equivalent).
- Prod forbids long-lived application secrets in git or world-readable env files.
- Dev may use OpenBao `-dev` or file storage with seeded secrets for parity.

## Consequences

- Operators must run/unseal (or auto-unseal) OpenBao and manage policies.
- App startup depends on OpenBao availability (readiness gated).
- Aligns on-prem and cloud: same secret paths, different seal/KMS backends.
