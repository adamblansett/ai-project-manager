import re
import time
from typing import Final

from fastapi import APIRouter, Depends, Request, Response
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.backlog.models import WorkItem
from app.core.audit import verify_audit_chain
from app.core.database import get_db
from app.dependencies.models import DependencyEdge
from app.dependencies.router import detect_cycles
from app.digests.models import StakeholderDigest

PROMETHEUS_CONTENT_TYPE: Final[str] = "text/plain; version=0.0.4; charset=utf-8"

_UUID_SEGMENT_RE = re.compile(
    r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?=/|$)"
)
_NUMERIC_SEGMENT_RE = re.compile(r"/\d+(?=/|$)")


def normalize_metric_path(path: str) -> str:
    """Collapse dynamic UUID/numeric path segments to bound Prometheus label cardinality."""
    normalized = _UUID_SEGMENT_RE.sub("/{id}", path)
    normalized = _NUMERIC_SEGMENT_RE.sub("/{id}", normalized)
    return normalized


class PMTelemetry:
    """Prometheus metric registry and recording facade for AI Project & Program Manager."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()

        self.http_requests_total = Counter(
            "pm_http_requests_total",
            "Total HTTP requests handled by AI Project & Program Manager",
            ["method", "path", "status_code"],
            registry=self.registry,
        )
        self.http_request_duration_seconds = Histogram(
            "pm_http_request_duration_seconds",
            "HTTP request latency in seconds",
            ["method", "path"],
            buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
            registry=self.registry,
        )

        self.backlog_work_items_total = Gauge(
            "pm_backlog_work_items_total",
            "Backlog work items grouped by hygiene status",
            ["hygiene_status"],
            registry=self.registry,
        )
        self.blocked_tickets_count = Gauge(
            "pm_blocked_tickets_count",
            "Active blocked dependency edges / blocked tickets",
            registry=self.registry,
        )
        self.dependency_cycles_detected = Gauge(
            "pm_dependency_cycles_detected",
            "Directed cross-team circular dependency cycles detected",
            registry=self.registry,
        )
        self.dependency_cycle_risk_active = Gauge(
            "pm_dependency_cycle_risk_active",
            "Circular dependency risk indicator (1=cycle active, 0=acyclic)",
            registry=self.registry,
        )
        self.critical_blockers_count = Gauge(
            "pm_critical_blockers_count",
            "Distinct high/critical upstream blocker ticket keys",
            registry=self.registry,
        )

        self.hitl_digest_approvals_total = Counter(
            "pm_hitl_digest_approvals_total",
            "Executive status digests approved via explicit human PM sign-off",
            registry=self.registry,
        )
        self.hitl_digest_published_total = Counter(
            "pm_hitl_digest_published_total",
            "Executive status digests published after HITL sign-off",
            registry=self.registry,
        )
        self.hitl_digest_blocked_409_total = Counter(
            "pm_hitl_digest_blocked_409_total",
            "Executive status digest publish attempts blocked with HTTP 409",
            registry=self.registry,
        )
        self.hitl_digests_pending_count = Gauge(
            "pm_hitl_digests_pending_count",
            "Executive status digests currently pending human PM approval",
            registry=self.registry,
        )

        self.worker_runs_total = Counter(
            "pm_worker_runs_total",
            "Scheduled and on-demand Celery worker sweep executions",
            ["task_key", "status"],
            registry=self.registry,
        )
        self.worker_last_run_timestamp_seconds = Gauge(
            "pm_worker_last_run_timestamp_seconds",
            "Unix timestamp of the last recorded worker sweep execution",
            ["task_key"],
            registry=self.registry,
        )

        self.audit_chain_valid = Gauge(
            "pm_audit_chain_valid",
            "Live SHA-256 audit hash-chain integrity status (1=valid, 0=tampered)",
            registry=self.registry,
        )
        self.audit_chain_entries_total = Gauge(
            "pm_audit_chain_entries_total",
            "Total persisted entries in the SHA-256 hash-chained audit ledger",
            registry=self.registry,
        )

        # Initialize baseline labeled series so /metrics always exports predictable gauges.
        self.backlog_work_items_total.labels(hygiene_status="clean").set(0)
        self.backlog_work_items_total.labels(hygiene_status="flagged").set(0)
        self.audit_chain_valid.set(1)

    def observe_http_request(
        self,
        *,
        method: str,
        path: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        normalized = normalize_metric_path(path)
        self.http_requests_total.labels(
            method=method.upper(),
            path=normalized,
            status_code=str(status_code),
        ).inc()
        self.http_request_duration_seconds.labels(
            method=method.upper(),
            path=normalized,
        ).observe(max(0.0, duration_seconds))

    def record_digest_approved(self) -> None:
        self.hitl_digest_approvals_total.inc()

    def record_digest_published(self) -> None:
        self.hitl_digest_published_total.inc()

    def record_digest_blocked_409(self) -> None:
        self.hitl_digest_blocked_409_total.inc()

    def record_worker_run(self, task_key: str, status: str = "success") -> None:
        self.worker_runs_total.labels(task_key=task_key, status=status).inc()
        self.worker_last_run_timestamp_seconds.labels(task_key=task_key).set(time.time())

    def render(self) -> bytes:
        return generate_latest(self.registry)


async def refresh_live_metrics(db: AsyncSession, telemetry: PMTelemetry) -> None:
    """Query live database state to refresh PMO operational and audit integrity gauges."""
    clean_count = (
        await db.execute(
            select(func.count()).select_from(WorkItem).where(WorkItem.hygiene_status == "clean")
        )
    ).scalar_one()
    flagged_count = (
        await db.execute(
            select(func.count()).select_from(WorkItem).where(WorkItem.hygiene_status == "flagged")
        )
    ).scalar_one()
    telemetry.backlog_work_items_total.labels(hygiene_status="clean").set(clean_count)
    telemetry.backlog_work_items_total.labels(hygiene_status="flagged").set(flagged_count)

    edges = list((await db.execute(select(DependencyEdge))).scalars().all())
    blocked_edges = [e for e in edges if e.status == "blocked"]
    cycles = detect_cycles(edges)
    critical_blockers = {
        e.upstream_key for e in blocked_edges if e.risk_level in ("high", "critical")
    }
    telemetry.blocked_tickets_count.set(len(blocked_edges))
    telemetry.dependency_cycles_detected.set(len(cycles))
    telemetry.dependency_cycle_risk_active.set(1 if cycles else 0)
    telemetry.critical_blockers_count.set(len(critical_blockers))

    pending_digests = (
        await db.execute(
            select(func.count())
            .select_from(StakeholderDigest)
            .where(StakeholderDigest.status == "pending_approval")
        )
    ).scalar_one()
    telemetry.hitl_digests_pending_count.set(pending_digests)

    audit_status = await verify_audit_chain(db)
    telemetry.audit_chain_valid.set(1 if audit_status["valid"] else 0)
    telemetry.audit_chain_entries_total.set(audit_status["total_entries"])


class PrometheusTelemetryMiddleware:
    """Pure ASGI middleware recording HTTP request counts and latency histograms."""

    def __init__(self, app: ASGIApp, telemetry: PMTelemetry) -> None:
        self.app = app
        self.telemetry = telemetry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET"))
        path = str(scope.get("path", "/"))
        start = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = time.perf_counter() - start
            self.telemetry.observe_http_request(
                method=method,
                path=path,
                status_code=status_code,
                duration_seconds=duration,
            )


metrics_router = APIRouter(tags=["telemetry"])


@metrics_router.get("/metrics")
async def prometheus_metrics(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Expose live Prometheus 0.0.4 metrics (rate-limit exempt)."""
    telemetry: PMTelemetry = request.app.state.telemetry
    await refresh_live_metrics(db, telemetry)
    return Response(content=telemetry.render(), media_type=PROMETHEUS_CONTENT_TYPE)
