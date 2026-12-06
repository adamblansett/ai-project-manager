from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backlog.models import WorkItem
from app.core.database import get_db
from app.dependencies.models import DependencyEdge
from app.digests.models import StakeholderDigest
from app.forecasting.models import DeliveryForecast

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


class DashboardSummary(BaseModel):
    total_work_items: int
    flagged_backlog_items: int
    blocked_dependencies: int
    active_forecasts: int
    pending_hitl_digests: int
    published_digests: int


@router.get("/summary", response_model=DashboardSummary)
async def get_dashboard_summary(db: AsyncSession = Depends(get_db)) -> DashboardSummary:
    """Return PMO portfolio health KPIs."""
    total_items = (await db.execute(select(func.count()).select_from(WorkItem))).scalar_one()
    flagged = (
        await db.execute(
            select(func.count())
            .select_from(WorkItem)
            .where(WorkItem.hygiene_status == "flagged")
        )
    ).scalar_one()
    blocked_deps = (
        await db.execute(
            select(func.count())
            .select_from(DependencyEdge)
            .where(DependencyEdge.status == "blocked")
        )
    ).scalar_one()
    forecasts = (
        await db.execute(select(func.count()).select_from(DeliveryForecast))
    ).scalar_one()
    pending_digests = (
        await db.execute(
            select(func.count())
            .select_from(StakeholderDigest)
            .where(StakeholderDigest.status == "pending_approval")
        )
    ).scalar_one()
    published_digests = (
        await db.execute(
            select(func.count())
            .select_from(StakeholderDigest)
            .where(StakeholderDigest.status == "published")
        )
    ).scalar_one()

    return DashboardSummary(
        total_work_items=total_items,
        flagged_backlog_items=flagged,
        blocked_dependencies=blocked_deps,
        active_forecasts=forecasts,
        pending_hitl_digests=pending_digests,
        published_digests=published_digests,
    )
