# Release

Release engineering artifacts (populated during implementation).

| Artifact | Purpose |
|----------|---------|
| `images/` | `docker save` tarballs per image plus `SHA256SUMS` (git-ignored; produced by `product/scripts/release-images.ps1`, loaded with `product/scripts/load-images.sh`) |
| `VERSION` / semver policy | Version numbering across services (planned) |
| `CHANGELOG.md` | Human-readable changes (planned) |
| `runbooks/` | [deploy-prod.md](runbooks/deploy-prod.md); backup, restore, Keycloak ops, incident (planned) |
| `notes/` | Per-release notes (planned) |

Releases are **product versions**, not prototype drops. A version is publishable only when the [Release 1 acceptance checklist](../docs/design/13-implementation-roadmap.md) (or the active release checklist in that doc) is signed and CI quality gates are green.

**R1 image distribution:** build artifacts are saved as compressed tarballs under `images/` (`<image>-<version>.tar.gz`) for `docker load` on a server or Docker Desktop; no mandatory remote registry for R1.

```text
scripts\release-images.ps1 -Version 0.1.0            # build + save (add -IncludeInfra for an air-gapped server)
scripts/load-images.sh release/images                # on the target: verify checksums, docker load
```

See: [`../docs/design/11-deployment.md`](../docs/design/11-deployment.md), [`../docs/design/14-product-engineering-standards.md`](../docs/design/14-product-engineering-standards.md), [`../docs/planning/decisions-2026-10-05.md`](../docs/planning/decisions-2026-10-05.md).
