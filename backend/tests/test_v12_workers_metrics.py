import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.backlog.models import WorkItem
from app.core.config import Settings
from app.core.models import AuditLog
from app.dependencies.models import DependencyEdge
from app.forecasting.models import SprintVelocity
from app.main import create_app
from app.workers.celery_app import celery_app, configure_celery_eager
from app.workers.tasks import (
    audit_chain_verify_sweep_task,
    backlog_hygiene_sweep_task,
    dependency_cycle_sweep_task,
    forecast_refresh_sweep_task,
)


def _metric_value(metrics_text: str, metric_name: str, labels: str | None = None) -> float:
    """Extract a single float sample value from Prometheus 0.0.4 exposition text."""
    if labels:
        pattern = rf"^{re.escape(metric_name)}\{{{re.escape(labels)}\}}\s+([0-9eE.+\-]+)$"
    else:
        pattern = rf"^{re.escape(metric_name)}\s+([0-9eE.+\-]+)$"
    match = re.search(pattern, metrics_text, flags=re.MULTILINE)
    assert match is not None, f"Metric {metric_name} ({labels}) not found in:\n{metrics_text}"
    return float(match.group(1))


@asynccontextmanager
async def _app_and_client(
    tmp_path: Path,
    *,
    db_name: str = "v12_test.db",
    eager: bool = True,
    rate_limit_rpm: int = 120,
) -> AsyncIterator[tuple[FastAPI, AsyncClient, str]]:
    db_url = f"sqlite+aiosqlite:///{(tmp_path / db_name).as_posix()}"
    cfg = Settings(
        app_env="test",
        database_url=db_url,
        auto_seed_demo_data=True,
        celery_task_always_eager=eager,
        rate_limit_enabled=True,
        rate_limit_requests_per_minute=rate_limit_rpm,
    )
    application = create_app(cfg)
    transport = ASGITransport(app=application)
    async with (
        application.router.lifespan_context(application),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield application, client, db_url


async def test_celery_beat_schedules_and_offline_eager_tasks(tmp_path: Path) -> None:
    """Verify all 4 Celery Beat schedules and offline task_always_eager task execution."""
    configure_celery_eager(True)
    assert celery_app.conf.task_always_eager is True
    assert set(celery_app.conf.beat_schedule.keys()) == {
        "pm-backlog-hygiene-sweep",
        "pm-dependency-cycle-sweep",
        "pm-forecast-refresh-sweep",
        "pm-audit-chain-verify-sweep",
    }

    async with _app_and_client(tmp_path, db_name="eager.db", eager=True) as (app, _client, db_url):
        # Seed additional edge creating a cycle, a drifted work item, and a new velocity sample.
        async with app.state.session_factory() as db:
            db.add(
                WorkItem(
                    issue_key="OPS-77",
                    title="Rotate webhook signing keys",
                    team_name="Security",
                    assignee=None,
                    story_points=13,
                    acceptance_criteria="short",
                    hygiene_status="clean",  # intentionally stale status for sweep to catch
                    hygiene_findings="outdated",
                    stale_days=21,
                )
            )
            db.add_all(
                [
                    DependencyEdge(
                        upstream_key="CYCLE-A",
                        downstream_key="CYCLE-B",
                        owner_team="Core",
                        risk_level="critical",
                        notes="A waits on B",
                        status="blocked",
                    ),
                    DependencyEdge(
                        upstream_key="CYCLE-B",
                        downstream_key="CYCLE-A",
                        owner_team="Platform",
                        risk_level="high",
                        notes="B waits on A",
                        status="blocked",
                    ),
                ]
            )
            db.add(
                SprintVelocity(
                    sprint_name="Sprint 25",
                    completed_points=40,
                    committed_points=40,
                )
            )
            await db.commit()

        # 1. Backlog hygiene sweep via offline Celery .delay()
        hygiene_res = backlog_hygiene_sweep_task.delay(database_url=db_url, actor="pytest-eager")
        hygiene = hygiene_res.get()
        assert hygiene["task_key"] == "backlog_hygiene_sweep"
        assert hygiene["total_scanned"] == 3
        assert hygiene["flagged_count"] == 2
        assert hygiene["missing_acceptance_criteria_count"] == 2
        assert hygiene["updated_count"] >= 1

        # 2. Cross-team dependency cycle & blocker sweep via .delay()
        cycle_res = dependency_cycle_sweep_task.delay(database_url=db_url, actor="pytest-eager")
        dep_sweep = cycle_res.get()
        assert dep_sweep["task_key"] == "dependency_cycle_sweep"
        assert dep_sweep["has_cycle"] is True
        assert dep_sweep["cycle_count"] >= 1
        assert dep_sweep["blocked_edges"] == 4
        assert "CYCLE-A" in dep_sweep["critical_blockers"]

        # 3. Empirical P50/P85/P95 forecast refresh via .delay()
        forecast_res = forecast_refresh_sweep_task.delay(database_url=db_url, actor="pytest-eager")
        forecast = forecast_res.get()
        assert forecast["task_key"] == "forecast_refresh_sweep"
        assert forecast["velocity_samples"] == 4
        assert forecast["refreshed_count"] >= 1
        first_f = forecast["forecasts"][0]
        assert first_f["p95_sprints"] >= first_f["p85_sprints"] >= first_f["p50_sprints"]

        # 4. SHA-256 audit-chain integrity verification via .delay()
        audit_res = audit_chain_verify_sweep_task.delay(database_url=db_url, actor="pytest-eager")
        audit = audit_res.get()
        assert audit["task_key"] == "audit_chain_verify_sweep"
        assert audit["valid"] is True
        assert audit["total_entries"] >= 4
        assert audit["broken_at_sequence"] is None


async def test_worker_api_schedules_and_rbac_protection(tmp_path: Path) -> None:
    """Verify worker schedule listing, RBAC enforcement (401/403), 404, and eager dispatch."""
    async with _app_and_client(tmp_path, db_name="rbac.db", eager=True) as (_app, client, _db_url):
        sched_res = await client.get("/api/v1/workers/schedules")
        assert sched_res.status_code == 200
        sched_data = sched_res.json()
        assert sched_data["always_eager"] is True
        task_keys = {item["task_key"] for item in sched_data["schedules"]}
        assert task_keys == {
            "backlog_hygiene_sweep",
            "dependency_cycle_sweep",
            "forecast_refresh_sweep",
            "audit_chain_verify_sweep",
        }

        # Missing role header -> 401
        missing_role = await client.post("/api/v1/workers/tasks/backlog_hygiene_sweep/run")
        assert missing_role.status_code == 401

        # Non-privileged viewer role -> 403
        forbidden = await client.post(
            "/api/v1/workers/tasks/backlog_hygiene_sweep/run",
            headers={"X-User-Role": "viewer"},
        )
        assert forbidden.status_code == 403

        # Unknown task key with admin role -> 404
        unknown = await client.post(
            "/api/v1/workers/tasks/does_not_exist/run",
            headers={"X-User-Role": "admin"},
        )
        assert unknown.status_code == 404

        # Authorized role dispatches all 4 tasks via eager mode cleanly
        for key in sorted(task_keys):
            run_res = await client.post(
                f"/api/v1/workers/tasks/{key}/run?mode=eager",
                headers={"X-User-Role": "program_manager", "X-Actor": "pm.lead@acme.dev"},
            )
            assert run_res.status_code == 200
            payload = run_res.json()
            assert payload["task_key"] == key
            assert payload["execution_mode"] == "eager"
            assert payload["status"] == "completed"
            assert payload["triggered_by"] == "pm.lead@acme.dev"
            assert payload["role"] == "program_manager"

        # Verify inline execution mode works as well
        inline_res = await client.post(
            "/api/v1/workers/tasks/audit_chain_verify_sweep/run?mode=inline",
            headers={"X-User-Role": "admin"},
        )
        assert inline_res.status_code == 200
        assert inline_res.json()["execution_mode"] == "inline"
        assert inline_res.json()["result"]["valid"] is True


async def test_metrics_rate_limit_exemption_and_prometheus_format(tmp_path: Path) -> None:
    """Verify API endpoints enforce rate limits (429) while root GET /metrics stays exempt."""
    async with _app_and_client(
        tmp_path,
        db_name="ratelimit.db",
        eager=True,
        rate_limit_rpm=2,
    ) as (_app, client, _db_url):
        r1 = await client.get("/api/v1/dashboard/summary")
        r2 = await client.get("/api/v1/dashboard/summary")
        r3 = await client.get("/api/v1/dashboard/summary")
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r3.status_code == 429
        assert "retry-after" in r3.headers

        # Root /metrics must remain completely exempt even after the client IP is rate-limited
        for _ in range(5):
            m_res = await client.get("/metrics")
            assert m_res.status_code == 200
            assert "text/plain" in m_res.headers["content-type"]
            assert "version=0.0.4" in m_res.headers["content-type"]


async def test_metrics_telemetry_counters_and_live_audit_tamper_gauge_flip(
    tmp_path: Path,
) -> None:
    """Verify Prometheus telemetry counters, gauges, and live SHA-256 audit tamper detection."""
    async with _app_and_client(tmp_path, db_name="telemetry.db", eager=True) as (
        app,
        client,
        _db_url,
    ):
        # Introduce a circular dependency via GitHub sync so cycle-risk gauges flip active
        sync_res = await client.post(
            "/api/v1/backlog/sync/github",
            json={
                "repository": "adamblansett/ai-project-manager",
                "team_name": "Platform",
                "issues": [
                    {
                        "number": 501,
                        "title": "Enable distributed tracing export",
                        "body": "Export OTLP spans.\nBlocked by #502",
                        "assignee": "maya",
                        "story_points": 5,
                    },
                    {
                        "number": 502,
                        "title": "Provision collector ingress",
                        "body": "Open gRPC port.\nDepends on #501",
                        "assignee": "liam",
                        "story_points": 3,
                    },
                ],
            },
        )
        assert sync_res.status_code == 201

        # Trigger a 409 HITL block, then approve and publish the seeded digest
        digests = (await client.get("/api/v1/digests")).json()
        digest_id = digests[0]["id"]
        blocked_res = await client.post(f"/api/v1/digests/{digest_id}/publish")
        assert blocked_res.status_code == 409

        approve_res = await client.post(
            f"/api/v1/digests/{digest_id}/approve",
            json={"approved_by": "VP Engineering"},
        )
        assert approve_res.status_code == 200

        publish_res = await client.post(f"/api/v1/digests/{digest_id}/publish")
        assert publish_res.status_code == 200

        # Run a worker sweep via RBAC-protected endpoint
        worker_res = await client.post(
            "/api/v1/workers/tasks/dependency_cycle_sweep/run",
            headers={"X-User-Role": "admin"},
        )
        assert worker_res.status_code == 200

        # Scrape /metrics while audit chain is healthy
        metrics_ok = await client.get("/metrics")
        assert metrics_ok.status_code == 200
        body_ok = metrics_ok.text

        assert "pm_http_requests_total" in body_ok
        assert "pm_http_request_duration_seconds_bucket" in body_ok
        assert _metric_value(body_ok, "pm_blocked_tickets_count") >= 4.0
        assert _metric_value(body_ok, "pm_dependency_cycles_detected") >= 1.0
        assert _metric_value(body_ok, "pm_dependency_cycle_risk_active") == 1.0
        assert _metric_value(body_ok, "pm_hitl_digest_blocked_409_total") == 1.0
        assert _metric_value(body_ok, "pm_hitl_digest_approvals_total") == 1.0
        assert _metric_value(body_ok, "pm_hitl_digest_published_total") == 1.0
        assert (
            _metric_value(
                body_ok,
                "pm_worker_runs_total",
                'status="success",task_key="dependency_cycle_sweep"',
            )
            == 1.0
        )
        assert _metric_value(body_ok, "pm_audit_chain_valid") == 1.0
        assert _metric_value(body_ok, "pm_audit_chain_entries_total") >= 5.0

        # Simulate out-of-band tampering directly in the database
        async with app.state.session_factory() as db:
            await db.execute(
                update(AuditLog)
                .where(AuditLog.sequence_num == 1)
                .values(summary="TAMPERED_OUT_OF_BAND_RECORD")
            )
            await db.commit()

        # Live /metrics scrape must immediately flip pm_audit_chain_valid from 1 -> 0
        metrics_tampered = await client.get("/metrics")
        assert metrics_tampered.status_code == 200
        assert _metric_value(metrics_tampered.text, "pm_audit_chain_valid") == 0.0

        # And the audit_chain_verify_sweep worker must detect broken_at_sequence == 1
        verify_worker = await client.post(
            "/api/v1/workers/tasks/audit_chain_verify_sweep/run?mode=inline",
            headers={"X-User-Role": "admin"},
        )
        assert verify_worker.status_code == 200
        assert verify_worker.json()["result"]["valid"] is False
        assert verify_worker.json()["result"]["broken_at_sequence"] == 1
