# ADR-005: Config-driven white-label branding

## Status

Accepted (design)

## Context

Product must not hardcode product name, company name, logo, or brand colors. Multiple tenants or resellers may rebrand the same software.

## Decision

Store branding and theme tokens in **tenant configuration** (DB + object storage). Web bootstraps tokens at runtime into CSS variables and UI context. QR schemes are configurable per tenant.

## Consequences

- No rebuild required for rebrand.
- Bootstrap endpoint and asset pipeline are P0.
- Developers must avoid string/color literals for brand concerns in components.
