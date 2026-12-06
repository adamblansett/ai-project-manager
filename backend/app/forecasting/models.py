import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SprintVelocity(Base):
    """Historical sprint velocity telemetry for throughput forecasting."""

    __tablename__ = "sprint_velocities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    sprint_name: Mapped[str] = mapped_column(String(48), index=True)
    completed_points: Mapped[int] = mapped_column(Integer)
    committed_points: Mapped[int] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class DeliveryForecast(Base):
    """Percentile (P50 / P85 / P95) sprint delivery forecast run."""

    __tablename__ = "delivery_forecasts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    initiative_name: Mapped[str] = mapped_column(String(120), index=True)
    remaining_points: Mapped[int] = mapped_column(Integer)
    p50_sprints: Mapped[float] = mapped_column(Float)
    p85_sprints: Mapped[float] = mapped_column(Float)
    p95_sprints: Mapped[float] = mapped_column(Float)
    confidence_notes: Mapped[str] = mapped_column(String(240))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
