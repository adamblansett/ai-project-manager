import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class WorkItem(Base):
    """Backlog ticket audited for acceptance criteria, story sizing, and ownership."""

    __tablename__ = "work_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    issue_key: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(160))
    team_name: Mapped[str] = mapped_column(String(64), index=True)
    assignee: Mapped[str | None] = mapped_column(String(80), nullable=True)
    story_points: Mapped[int] = mapped_column(Integer, default=3)
    acceptance_criteria: Mapped[str] = mapped_column(Text, default="")
    hygiene_status: Mapped[str] = mapped_column(String(24), default="clean", index=True)
    hygiene_findings: Mapped[str] = mapped_column(Text, default="")
    stale_days: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
