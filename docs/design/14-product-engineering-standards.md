# 14 — Product Engineering Standards

Definition of engineering quality for this product. Applies to all services and the web app from the first commit of application code.

## 1. Definition of Done (feature)

A feature is done only when all apply:

1. Meets acceptance criteria in [Implementation Roadmap](13-implementation-roadmap.md)  
2. OpenAPI updated; client types regenerated if applicable  
3. Migrations included and reversible or expand/contract safe  
4. Unit tests for domain rules; integration tests for API + DB  
5. AuthZ cases covered (anonymous, wrong role, wrong tenant, out-of-scope facility)  
6. i18n keys added for `en`, `hi`, `ar` (no missing-key CI failures)  
7. No hardcoded brand strings/colors for product identity  
8. Logs/metrics/traces meaningful for the new path  
9. Docs updated if behavior or ops change  
10. Code reviewed; CI green including image scan  

## 2. Forbidden in product code

- Hardcoded dashboard metrics, allocation picks, or inventory lists as API responses  
- `TODO: secure later` on business endpoints  
- Committing secrets, realm admin passwords, or prod `.env`  
- Cross-service direct DB writes  
- Product/company name or logo URLs baked into components (use bootstrap/branding context)  
- Skipping idempotency on stock mutations  

## 3. CI quality gates (Release 1+)

| Gate | Required |
|------|----------|
| Format / lint | Yes |
| Typecheck | Yes |
| Unit tests | Yes |
| Integration tests (Testcontainers) | Yes for domain services |
| OpenAPI validation | Yes |
| i18n key parity | Yes |
| E2E smoke (Playwright) | Yes on main/release |
| Container build | Yes |
| Vulnerability scan | Yes (fail on critical) |

## 4. API standards

- Problem+json errors with stable `code`  
- `Idempotency-Key` on stock-mutating POSTs  
- Pagination on all list endpoints  
- Versioned paths (`/v1`)  
- Explicit timeouts and retries on service-to-service calls  

## 5. Data standards

- UUID PKs; `tenant_id` on tenant-owned tables  
- `timestamptz` only  
- Ledger append-only  
- Seeds only via explicit non-prod jobs/profiles  

## 6. Frontend standards

- Server/client boundaries clear; tokens not in `localStorage` if BFF cookies used  
- Theme via CSS variables from bootstrap  
- RTL-safe layout primitives  
- No dead prototype routes or showcase pages in production builds  

## 7. Security standards

- Default deny  
- Principle of least privilege for DB users and service accounts  
- Dependabot/renovate (or equivalent) for dependency updates  
- Threat notes for new external integrations in ADR or security review  

## 8. Release standards

- Semantic versioning per deployable (aligned release train documented in `release/`)  
- Changelog required for tagged releases  
- RC deployed to staging; acceptance checklist executed  
- Rollback procedure verified for each major release  

## Related

- [NFR](12-nfr.md)
- [Tests](../../tests/README.md)
- [Release acceptance](13-implementation-roadmap.md)
