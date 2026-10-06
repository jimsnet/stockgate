# 07 — Auth & Security (Keycloak)

## 1. Goals

- Central identity with **Keycloak** (OIDC / OAuth 2.1).
- Fine-grained **RBAC** plus **warehouse/facility scopes**.
- Zero trust between services: validate JWT on every request.
- Audit actor on every inventory mutation.

## 2. Realm design

| Item | Recommendation |
|------|----------------|
| Realm | One realm per deployment (multi-tenant via groups/attributes) **or** realm-per-tenant for strong isolation |
| Default product model | **Single realm**, tenants as Keycloak groups / user attributes `tenant_id` (realm-per-tenant supported for high-isolation customers) |
| Clients | `wms-web` (public PKCE), `wms-gateway` / services (confidential or bearer-only) |
| Token | Access token JWT; short TTL (5–15 min); refresh via Keycloak |

### Tenancy model

- User attribute or group: `tenant_id=<uuid>` (required)
- Multi-tenant users via organization/claim mapping where licensed
- Services **reject** tokens missing `tenant_id` on all business APIs
- Isolation proven by automated tests every release

## 3. Roles

| Role | Capabilities |
|------|--------------|
| `platform_admin` | All tenants (ops only; break-glass) |
| `tenant_admin` | Branding, users invite mapping, facilities, flags |
| `supervisor` | Approve issues/adjustments, QC overrides, transfer exceptions |
| `quality_inspector` | Pass/fail inbound QC; scan Mark quality checked |
| `operator` | Receive, putaway, transfer, fulfill, scan lifecycle actions, print |
| `viewer` | Read-only dashboards and inventory |

| `service_worker` | Service account only (outbox/async worker); least privilege |

Realm roles are mapped into a flat top-level `roles` claim (also present in `realm_access.roles`).

**Implemented realm (`infra/keycloak/realm/wms-realm.json`):** realm `wms`; locales en/hi/ar; clients `wms-web` (confidential BFF, PKCE S256), `wms-api` (bearer-only audience), `wms-worker` (client credentials); mappers emit `tenant_id`, `facility_scopes`, `roles` and audience `wms-api`. `tenant_id` and `facility_scopes` are managed user-profile attributes editable only by admins. Non-prod demo users (one per role, password `DEV_USER_PASSWORD`, no forced change) are seeded by the dev overlay only.

## 4. Facility scopes

Keycloak **authorization services** or custom claim:

```json
{
  "tenant_id": "...",
  "facility_scopes": ["WH-01", "WH-01.*"],
  "roles": ["operator"]
}
```

Rules:

- `*` = all facilities in tenant (admin/supervisor typical).
- Pattern `WH-01.*` = warehouse and children.
- Inventory queries filter by intersection of requested scope and token scopes.
- Mutations must target an in-scope facility.

## 5. Web login flow

```text
1. User opens web app
2. Bootstrap loads branding (public)
3. User clicks Sign in → Keycloak (PKCE)
4. Redirect back with code → Next.js route handler exchanges / stores tokens (HTTP-only secure cookies preferred)
5. API calls send Bearer access token (BFF pattern) or cookie session
```

**Preferred:** Next.js BFF holds tokens in encrypted HTTP-only cookies; browser never sees refresh token.

## 6. Service validation

1. Fetch JWKS from Keycloak (`/realms/{realm}/protocol/openid-connect/certs`).
2. Validate `iss`, `aud`/`azp`, `exp`, signature.
3. Extract `sub`, `tenant_id`, roles, facility_scopes.
4. Enforce authorization in dependency/middleware.

## 7. Service-to-service

- **User token propagation** for interactive flows (default).
- **Client credentials** for workers with narrow roles (required for outbox/async).

Workers use service account `service-worker` with least privilege; ledger `actor_user_id` records initiating user when available, else the service account id.

## 8. Security controls

| Control | Requirement |
|---------|-------------|
| TLS | Required outside local dev |
| Secrets | **OpenBao**; never commit secrets to git |
| Kafka | Internal network; SASL/ACL in prod |
| Telemetry | No secrets/PII in OTel attributes; disable via config when required |
| CORS | Allow only web origin(s) |
| CSRF | Required if cookie session |
| Rate limit | Gateway + auth endpoints |
| Password policy | Keycloak policies |
| Brute force | Keycloak built-in |
| Audit | Login events in Keycloak; domain audit in ledger |
| PII | Minimize in logs; no tokens in logs |

## 9. Legacy auth mapping (capability reference only)

| Legacy reference | Product |
|------------------|---------|
| Manus OAuth | Keycloak OIDC |
| JWT cookie `app_session_id` | BFF session / Keycloak tokens |
| `OWNER_OPEN_ID` admin bootstrap | Realm role assignment + runbook |
| Public inventory procedures | All inventory APIs authenticated + scoped |

## 10. Bootstrap admin

1. Create realm, clients, roles via Keycloak realm JSON import (versioned in `infra/keycloak/`).
2. Non-prod only: seed `admin@example.com` with `tenant_admin` and forced password change.
3. Production: no default passwords; admin created via controlled runbook / IdP federation.
4. Keycloak admin console must not be publicly exposed in prod profiles.

## Related

- [ADR-002](../adr/002-keycloak-oidc.md)
- [Frontend UX](08-frontend-ux.md)
- [Deployment](11-deployment.md)
