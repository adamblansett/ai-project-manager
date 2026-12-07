from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.core.pii import redact_pii
from app.main import create_app


@asynccontextmanager
async def _client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    db_file = tmp_path / "ai_pm_test.db"
    cfg = Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        auto_seed_demo_data=True,
    )
    app = create_app(cfg)
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield client


async def test_pm_backlog_dependencies_and_forecasting(tmp_path: Path) -> None:
    async with _client(tmp_path) as client:
        summary = await client.get("/api/v1/dashboard/summary")
        assert summary.status_code == 200
        assert summary.json()["total_work_items"] == 2
        assert summary.json()["blocked_dependencies"] == 2

        linted = await client.post(
            "/api/v1/backlog/lint",
            json={
                "issue_key": "API-301",
                "title": "Rewrite telemetry ingestion pipeline",
                "team_name": "Backend",
                "assignee": "",
                "story_points": 13,
                "acceptance_criteria": "soon",
                "stale_days": 16,
            },
        )
        assert linted.status_code == 201
        assert linted.json()["hygiene_status"] == "flagged"
        assert "Oversized story" in linted.json()["hygiene_findings"]

        risks = await client.get("/api/v1/dependencies/risks")
        assert risks.status_code == 200
        assert risks.json()["blocked_edges"] == 2
        assert "PLAT-104" in risks.json()["critical_blockers"]

        forecast = await client.post(
            "/api/v1/forecasting/run",
            json={"initiative_name": "Multi-Region Failover", "remaining_points": 88},
        )
        assert forecast.status_code == 201
        f_data = forecast.json()
        assert f_data["p95_sprints"] >= f_data["p85_sprints"] >= f_data["p50_sprints"]


async def test_pm_hitl_digest_gate_and_audit(tmp_path: Path) -> None:
    async with _client(tmp_path) as client:
        digests = (await client.get("/api/v1/digests")).json()
        digest_id = digests[0]["id"]

        blocked = await client.post(f"/api/v1/digests/{digest_id}/publish")
        assert blocked.status_code == 409

        approved = await client.post(
            f"/api/v1/digests/{digest_id}/approve",
            json={"approved_by": "Principal PM"},
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "approved"

        published = await client.post(f"/api/v1/digests/{digest_id}/publish")
        assert published.status_code == 200
        assert published.json()["status"] == "published"

        verify = (await client.get("/api/v1/audit/verify")).json()
        assert verify["valid"] is True
        assert verify["total_entries"] >= 3


def test_pm_stakeholder_pii_redaction() -> None:
    sample = "Exec sponsor vp@company.example.com direct line 555-909-1234"
    res = redact_pii(sample)
    assert res.redactions_count == 2
    assert "[REDACTED_EMAIL]" in res.redacted_text
    assert "[REDACTED_PHONE]" in res.redacted_text


async def test_pm_v11_github_sync_dedup_blockers_and_cycle_alert(tmp_path: Path) -> None:
    async with _client(tmp_path) as client:
        sync_payload = {
            "repository": "adamblansett/platform-core",
            "team_name": "Platform",
            "issues": [
                {
                    "number": 101,
                    "title": "Ship OAuth callback handler",
                    "body": "Given valid OAuth code exchange.\nBlocked by #102",
                    "assignee": "alice",
                    "story_points": 5,
                },
                {
                    "number": 102,
                    "title": "Configure Secret Manager KMS bindings",
                    "body": "Requires IAM secret accessor role.\nDepends on #101",
                    "assignee": "bob",
                    "story_points": 3,
                },
            ],
        }
        res = await client.post("/api/v1/backlog/sync/github", json=sync_payload)
        assert res.status_code == 201
        data = res.json()
        assert data["synced"] == 2
        assert data["skipped_duplicates"] == 0
        assert data["dependencies_created"] == 2
        assert data["has_cycle"] is True
        assert "GH-101" in data["critical_blockers"]
        assert "GH-102" in data["critical_blockers"]

        res_dup = await client.post("/api/v1/backlog/sync/github", json=sync_payload)
        assert res_dup.status_code == 201
        dup_data = res_dup.json()
        assert dup_data["synced"] == 0
        assert dup_data["skipped_duplicates"] == 2
        assert dup_data["dependencies_created"] == 0
