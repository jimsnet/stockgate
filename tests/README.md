# Tests

Cross-cutting test strategy for the **product-grade** Warehouse Management Platform. Executable tests will live beside services/apps; this folder owns strategy, fixtures policy, and release quality gates.

## Pyramid

| Layer | Responsibility | Tools |
|-------|----------------|-------|
| Unit | Domain allocation, ledger invariants, authZ helpers | pytest / Vitest |
| API integration | HTTP + Postgres (Testcontainers) | pytest + httpx |
| Contract | OpenAPI conformance | schemathesis / spectral |
| E2E | Critical journeys J1–J5 | Playwright |
| Security | Anonymous / wrong-tenant / scope denials | integration + e2e |
| i18n | Missing keys, RTL smoke | CI script + Playwright |
| Performance | NFR soak for allocation and posting | k6 or Locust (Release 2 gate; baseline in R1) |

## Mandatory property tests (every release)

1. Idempotent posting never doubles quantity.  
2. `available` excludes pending QC and failed QC; equals QC-cleared on-hand minus reserved.  
3. FEFO / FIFO ordering respects expiry / received_at on cleared stock only.  
4. Cross-tenant access denied.  
5. Facility scope enforcement on mutate and read.  
6. Compensating ledger entries for adjustments remain append-only.  
7. Set explosion mints exactly N suffix identities `{base}-1`…`{base}-N`.  
8. Consume/allocate rejected while qc_status is pending or failed.

## Fixtures policy

- Use factories/builders; do not call production APIs with hardcoded “demo metrics.”  
- Non-prod seed profiles are explicit and disabled in prod compose/Helm values.  
- Snapshot branding assets in SeaweedFS testcontainer where label tests require them.

## Mapping

- Journeys / personas: [`../docs/design/01-vision-and-scope.md`](../docs/design/01-vision-and-scope.md)  
- Ship gate: [`../docs/design/13-implementation-roadmap.md`](../docs/design/13-implementation-roadmap.md) (*Release 1 — Acceptance criteria*)  
- Engineering DoD: [`../docs/design/14-product-engineering-standards.md`](../docs/design/14-product-engineering-standards.md)

## Phase 0 note

Executable suites start with application code in Phase 1+; strategy above is binding from the first feature PR.
