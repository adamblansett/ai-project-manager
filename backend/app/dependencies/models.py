import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class DependencyEdge(Base):
    """Cross-team dependency link tracked for blockers and circular chains."""

    __tablename__ = "dependency_edges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    upstream_key: Mapped[str] = mapped_column(String(32), index=True)
    downstream_key: Mapped[str] = mapped_column(String(32), index=True)
    owner_team: Mapped[str] = mapped_column(String(64))
    risk_level: Mapped[str] = mapped_column(String(24), index=True)
    notes: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="blocked", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
