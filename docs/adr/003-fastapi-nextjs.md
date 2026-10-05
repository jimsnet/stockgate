# ADR-003: FastAPI microservices + Next.js frontend

## Status

Accepted (design)

## Context

Stakeholders require Python for API/backend services and Next.js for the frontend, in a microservice-friendly layout.

## Decision

- **FastAPI** (+ SQLAlchemy/SQLModel or equivalent) for Python HTTP services.
- **Next.js App Router** for the UI.
- OpenAPI as the contract between web and services.
- Celery/RQ worker for async jobs.

## Consequences

- Clear separation of UI and domain APIs.
- Strong typing via OpenAPI client generation.
- Team must maintain Python and TypeScript toolchains.
