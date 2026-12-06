# AI Project & Program Manager

> Open-source, self-hosted AI project and program management workbench for backlog hygiene linting, cross-team dependency risk mapping, P50/P85/P95 delivery forecasting, and HITL-gated executive status digests.

**Roadmap Stage:** Phase 3 — Engineering, Security, Customer & Operational Specialists · **Status:** MVP Workbench Released (`v1.0.0`)

## Core Capabilities

- **Backlog Hygiene Linter (`/api/v1/backlog`):** Flags missing acceptance criteria, oversized stories (`> 8` pts), unassigned items, and stale tickets.
- **Cross-Team Dependency & Cycle Graph (`/api/v1/dependencies`):** Detects blocked chains and directed dependency cycles across teams.
- **Empirical Delivery Forecasting (`/api/v1/forecasting`):** Runs deterministic P50/P85/P95 sprint completion forecasts from historical sprint velocities.
- **HITL Stakeholder Digest Gate (`/api/v1/digests`):** Enforces an explicit HTTP `409 Conflict` Human-in-the-Loop PM approval gate before broadcasting executive RAG status updates.
- **Cryptographic Audit Trail & PII Scrubbing (`/api/v1/audit`):** SHA-256 hash-chained audit ledger with chain verification plus deterministic PII redaction (`redact_pii`) prior to cloud LLM calls.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the domain module plan.

## License

Licensed under the [MIT License](LICENSE).
