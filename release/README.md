# Release

Release engineering artifacts (populated during implementation).

| Planned artifact | Purpose |
|------------------|---------|
| `VERSION` / semver policy | Version numbering across services |
| `CHANGELOG.md` | Human-readable changes |
| `runbooks/` | Backup, restore, Keycloak ops, incident |
| `notes/` | Per-release notes |

Releases are **product versions**, not prototype drops. A version is publishable only when the [Release 1 acceptance checklist](../docs/design/13-implementation-roadmap.md) (or the active release checklist in that doc) is signed and CI quality gates are green.

No application releases until Phase 0 design sign-off and Phase 1 scaffold exist.

**R1 image distribution:** build artifacts are saved as compressed tarballs under `images/` (e.g. `release/images/<service>-<version>.tar.gz`) for `docker load` on server and Desktop—no mandatory remote registry for R1.

See: [`../docs/design/11-deployment.md`](../docs/design/11-deployment.md), [`../docs/design/14-product-engineering-standards.md`](../docs/design/14-product-engineering-standards.md), [`../docs/planning/decisions-2026-10-05.md`](../docs/planning/decisions-2026-10-05.md).
