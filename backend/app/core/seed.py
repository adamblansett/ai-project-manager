from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.backlog.models import WorkItem
from app.core.audit import record_audit_event
from app.core.config import Settings
from app.dependencies.models import DependencyEdge
from app.digests.models import StakeholderDigest
from app.forecasting.models import DeliveryForecast, SprintVelocity


async def seed_demo_data(
    session_factory: async_sessionmaker[AsyncSession], _settings: Settings
) -> None:
    """Idempotently populate PMO backlog items, dependencies, velocities, and digests."""
    async with session_factory() as db:
        count = (await db.execute(select(func.count()).select_from(WorkItem))).scalar_one()
        if count > 0:
            return

        w1 = WorkItem(
            issue_key="PLAT-104",
            title="Implement OAuth2 PKCE refresh rotation",
            team_name="Identity",
            assignee="Elena Rostova",
            story_points=5,
            acceptance_criteria="Given expired refresh token, return 401 and revoke token family.",
            hygiene_status="clean",
            hygiene_findings="Sprint-ready: acceptance criteria and sizing verified.",
            stale_days=2,
        )
        w2 = WorkItem(
            issue_key="DATA-219",
            title="Migrate billing warehouse events to partitioned tables",
            team_name="Data Platform",
            assignee=None,
            story_points=13,
            acceptance_criteria="TBD",
            hygiene_status="flagged",
            hygiene_findings=(
                "Missing clear acceptance criteria. | Oversized story (13 pts > 8); split "
                "before sprint commit. | No assignee specified. | Ticket stale for 19 days."
            ),
            stale_days=19,
        )
        db.add_all([w1, w2])

        e1 = DependencyEdge(
            upstream_key="PLAT-104",
            downstream_key="CHECKOUT-88",
            owner_team="Identity",
            risk_level="high",
            notes="Checkout SSO sign-in flow blocked pending PKCE rotation merge.",
            status="blocked",
        )
        e2 = DependencyEdge(
            upstream_key="DATA-219",
            downstream_key="REVOPS-41",
            owner_team="Data Platform",
            risk_level="medium",
            notes="Revenue dashboard refresh waits on partitioned event backfill.",
            status="blocked",
        )
        db.add_all([e1, e2])

        v1 = SprintVelocity(sprint_name="Sprint 22", completed_points=26, committed_points=28)
        v2 = SprintVelocity(sprint_name="Sprint 23", completed_points=31, committed_points=32)
        v3 = SprintVelocity(sprint_name="Sprint 24", completed_points=22, committed_points=30)
        db.add_all([v1, v2, v3])

        f1 = DeliveryForecast(
            initiative_name="Enterprise SSO GA",
            remaining_points=64,
            p50_sprints=2.5,
            p85_sprints=2.9,
            p95_sprints=3.2,
            confidence_notes="Derived from 3 sprints (min=22 pts).",
        )
        db.add(f1)

        d1 = StakeholderDigest(
            week_label="2026-W49",
            rag_status="AMBER",
            summary_markdown=(
                "[mock] Status AMBER: Identity unblock targets Wednesday; Data Platform "
                "story DATA-219 requires decomposition."
            ),
            status="pending_approval",
        )
        db.add(d1)
        await db.flush()

        await record_audit_event(
            db,
            actor="ai-pm-bootstrap",
            action="program_workspace_seeded",
            entity_type="stakeholder_digest",
            entity_id=d1.id,
            summary="Seeded backlog items, dependencies, sprint velocities, and weekly digest.",
        )
        await db.commit()
