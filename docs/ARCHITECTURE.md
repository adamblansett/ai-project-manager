# AI Project & Program Manager — Architecture Blueprint

## Overview

Open-source, self-hosted AI project and program management platform for automated backlog grooming, dependency and blocker detection, scope-creep alerts, milestone forecasting, and stakeholder status digests.

This starter repository establishes the production baseline (typed configuration, security headers, health endpoints, CI checks, and Docker Compose topology) so domain features can be implemented cleanly without re-scaffolding infrastructure.

## Planned Domain Modules (`backend/app/`)

- `backlog/` — Ticket ingestion, readiness scoring, story-splitting suggestions, and hygiene rules
- `dependencies/` — DAG blocker detector, critical-path analyzer, and cross-team handoff tracker
- `forecasting/` — Velocity modeling, scope-creep drift detector, and milestone confidence intervals
- `digests/` — Evidence-cited stakeholder status composer with HITL publishing gates

## Security & Operational Invariants

1. **Fail-Fast Production Validation:** `validate_production_security()` refuses startup in `APP_ENV=production` if default dev secrets or wildcard CORS origins remain active.
2. **Cloud PII Redaction:** Outbound cloud LLM adapters run PII scrubbing when `LLM_REDACT_PII_FOR_CLOUD=true`.
3. **Human-in-the-Loop Approvals:** High-impact external writes (emails, accounting entries, identity changes, record merges) require explicit review states and immutable audit trails.
4. **Non-Root Containers:** Both the FastAPI API image and Nginx frontend image run as non-root users with `/api/v1/health/live` and `/api/v1/health/ready` probes.
