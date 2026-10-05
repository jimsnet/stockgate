# ADR-002: Keycloak for authentication and roles

## Status

Accepted (design)

## Context

Prototype used Manus OAuth, coupling deployments to a proprietary runtime. This product must run cloud or on-prem with open-source identity.

## Decision

Use **Keycloak** as the OIDC identity provider for login, tokens, realm roles, and tenant/facility claims. Prefer Next.js BFF session pattern for the web app.

## Consequences

- Portable SSO; can federate corporate IdPs later.
- Operators must run/maintain Keycloak (or use a hosted Keycloak-compatible service).
- Application auth code validates JWT/JWKS instead of custom OAuth proprietary SDK.
