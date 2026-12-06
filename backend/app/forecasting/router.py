import math
from datetime import datetime

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.database import get_db
from app.forecasting.models import DeliveryForecast, SprintVelocity

router = APIRouter(prefix="/forecasting", tags=["forecasting"])


class ForecastRunIn(BaseModel):
    initiative_name: str = Field(..., min_length=2, max_length=120)
    remaining_points: int = Field(..., ge=1)


class SprintVelocityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    sprint_name: str
    completed_points: int
    committed_points: int
    recorded_at: datetime


class DeliveryForecastOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    initiative_name: str
    remaining_points: int
    p50_sprints: float
    p85_sprints: float
    p95_sprints: float
    confidence_notes: str
    created_at: datetime


def compute_percentiles(
    remaining_points: int, velocities: list[int]
) -> tuple[float, float, float]:
    """Deterministically derive P50, P85, and P95 sprint counts from historical throughput."""
    ordered = sorted(v for v in velocities if v > 0) or [24]
    n = len(ordered)
    median_v = ordered[n // 2]
    low_15_v = ordered[max(0, math.floor((n - 1) * 0.15))]
    min_v = ordered[0]
    p50 = round(remaining_points / median_v, 1)
    p85 = round(remaining_points / max(1, low_15_v), 1)
    p95 = round(remaining_points / max(1, min_v) * 1.1, 1)
    return p50, max(p50, p85), max(p50, p85, p95)


@router.get("/velocities", response_model=list[SprintVelocityOut])
async def list_velocities(db: AsyncSession = Depends(get_db)) -> list[SprintVelocityOut]:
    """List historical sprint velocity samples."""
    rows = (
        (await db.execute(select(SprintVelocity).order_by(SprintVelocity.recorded_at.asc())))
        .scalars()
        .all()
    )
    return [SprintVelocityOut.model_validate(r) for r in rows]


@router.get("/forecasts", response_model=list[DeliveryForecastOut])
async def list_forecasts(db: AsyncSession = Depends(get_db)) -> list[DeliveryForecastOut]:
    """List P50/P85/P95 delivery forecast simulations."""
    rows = (
        (await db.execute(select(DeliveryForecast).order_by(DeliveryForecast.created_at.desc())))
        .scalars()
        .all()
    )
    return [DeliveryForecastOut.model_validate(r) for r in rows]


@router.post("/run", response_model=DeliveryForecastOut, status_code=status.HTTP_201_CREATED)
async def run_forecast(
    payload: ForecastRunIn, db: AsyncSession = Depends(get_db)
) -> DeliveryForecastOut:
    """Run deterministic P50/P85/P95 delivery forecast using empirical sprint velocity."""
    vel_rows = (await db.execute(select(SprintVelocity))).scalars().all()
    velocities = [v.completed_points for v in vel_rows]
    p50, p85, p95 = compute_percentiles(payload.remaining_points, velocities)
    forecast = DeliveryForecast(
        initiative_name=payload.initiative_name.strip(),
        remaining_points=payload.remaining_points,
        p50_sprints=p50,
        p85_sprints=p85,
        p95_sprints=p95,
        confidence_notes=(
            f"Derived from {len(velocities)} sprints (min={min(velocities or [24])} pts)."
        ),
    )
    db.add(forecast)
    await db.flush()
    await record_audit_event(
        db,
        actor="ai-pm-forecaster",
        action="forecast_generated",
        entity_type="delivery_forecast",
        entity_id=forecast.id,
        summary=f"{forecast.initiative_name}: P50={p50}s, P85={p85}s, P95={p95}s",
    )
    await db.commit()
    await db.refresh(forecast)
    return DeliveryForecastOut.model_validate(forecast)
