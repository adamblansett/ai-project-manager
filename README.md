# AI Project & Program Manager

> Open-source, self-hosted AI project and program management workbench for backlog hygiene linting, cross-team dependency risk mapping, P50/P85/P95 delivery forecasting, and HITL-gated executive status digests.

**Roadmap Stage:** Phase 3 — Engineering, Security, Customer & Operational Specialists · **Status:** Production Hardened (`v1.2.0`)

## Core Capabilities

- **Backlog Hygiene Linter & GitHub Sync (`/api/v1/backlog`, `/api/v1/backlog/sync/github`):** Flags missing acceptance criteria, oversized stories (`> 8` pts), unassigned items, and stale tickets, with idempotent GitHub Issues batch sync and `Blocked by #N` DAG edge extraction.
- **Cross-Team Dependency & Cycle Graph (`/api/v1/dependencies`):** Detects blocked chains and directed dependency cycles across teams.
- **Empirical Delivery Forecasting (`/api/v1/forecasting`):** Runs deterministic P50/P85/P95 sprint completion forecasts from historical sprint velocities.
- **HITL Stakeholder Digest Gate (`/api/v1/digests`):** Enforces an explicit HTTP `409 Conflict` Human-in-the-Loop PM approval gate before broadcasting executive RAG status updates.
- **Celery Beat Scheduled Sweeps (`/api/v1/workers/schedules`, `/api/v1/workers/tasks/{task_key}/run`):** Runs periodic backlog hygiene sweeps, dependency cycle & blocker scans, P50/P85/P95 forecast refreshes, and SHA-256 audit-chain integrity verification via `celery-worker` and `celery-beat`, with RBAC-protected on-demand dispatch and offline `task_always_eager` support.
- **Prometheus Telemetry (`/metrics`):** Rate-limit-exempt Prometheus `0.0.4` metrics exposing HTTP request counts/latency, blocked-ticket & cycle-risk gauges, HITL digest approval and 409-block counters, worker sweep run counters, and a live SHA-256 audit-chain health gauge.
- **Cryptographic Audit Trail & PII Scrubbing (`/api/v1/audit`):** SHA-256 hash-chained audit ledger with chain verification plus deterministic PII redaction (`redact_pii`) prior to cloud LLM calls.
- **Playwright E2E Verification (`frontend/e2e/project-manager.spec.ts`):** Deterministic Chromium E2E test suite verifying dashboard KPIs, backlog linting & dependency cycle detection, HTTP 409 HITL digest gating, and SHA-256 audit chain verification in CI.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the domain module plan.

## License

Licensed under the [MIT License](LICENSE).
