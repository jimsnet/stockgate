# ADR-013: S3-compatible object storage via SeaweedFS (replaces MinIO)

## Status

Accepted — 2026-10-05

## Context

Design originally named MinIO for logos and label assets. During Phase 1 infra bring-up the official `minio/minio` and `minio/mc` images were no longer pullable (Docker Hub: access denied; Quay: unauthorized). The product only needs a small S3-compatible store for branding assets and rendered labels.

## Decision

- Use **SeaweedFS** (Apache-2.0) as the bundled object store in Docker Compose (service `objectstore`, S3 API on port 8333).
- Application code talks only to the **generic S3 API** via `S3_ENDPOINT`, `S3_REGION`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET_*`. No vendor-specific SDK or admin API.
- Bucket creation uses the standard AWS CLI image (`objectstore-init`), so it works against any S3 service.
- In cloud deployments the bundled store can be dropped and `S3_*` pointed at a managed S3 service.

## Consequences

- Supersedes MinIO references in design docs; service/env names are `objectstore` / `S3_*`.
- Credentials still come from OpenBao in production.
- Backup runbook covers the `objectstore-data` volume.
- If SeaweedFS proves unsuitable, replacing it is a Compose change only.
