from datetime import datetime

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backlog.models import WorkItem
from app.core.audit import record_audit_event
from app.core.database import get_db

router = APIRouter(prefix="/backlog", tags=["backlog"])


class WorkItemLintIn(BaseModel):
    issue_key: str = Field(..., min_length=2, max_length=32)
    title: str = Field(..., min_length=3, max_length=160)
    team_name: str = Field(default="Core Platform", max_length=64)
    assignee: str | None = None
    story_points: int = Field(default=5, ge=1)
    acceptance_criteria: str = Field(default="")
    stale_days: int = Field(default=0, ge=0)


class WorkItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    issue_key: str
    title: str
    team_name: str
    assignee: str | None
    story_points: int
    acceptance_criteria: str
    hygiene_status: str
    hygiene_findings: str
    stale_days: int
    created_at: datetime


def evaluate_hygiene(
    *, assignee: str | None, story_points: int, acceptance_criteria: str, stale_days: int
) -> tuple[str, str]:
    """Deterministically lint a backlog item for readiness gaps."""
    findings: list[str] = []
    if len(acceptance_criteria.strip()) < 10:
        findings.append("Missing clear acceptance criteria.")
    if story_points > 8:
        findings.append(f"Oversized story ({story_points} pts > 8); split before sprint commit.")
    if not assignee or not assignee.strip():
        findings.append("No assignee specified.")
    if stale_days >= 14:
        findings.append(f"Ticket stale for {stale_days} days without movement.")
    if not findings:
        return "clean", "Sprint-ready: acceptance criteria and sizing verified."
    return "flagged", " | ".join(findings)


@router.get("", response_model=list[WorkItemOut])
async def list_work_items(db: AsyncSession = Depends(get_db)) -> list[WorkItemOut]:
    """List backlog work items and their hygiene findings."""
    rows = (
        (await db.execute(select(WorkItem).order_by(WorkItem.created_at.desc())))
        .scalars()
        .all()
    )
    return [WorkItemOut.model_validate(r) for r in rows]


@router.post("/lint", response_model=WorkItemOut, status_code=status.HTTP_201_CREATED)
async def lint_work_item(
    payload: WorkItemLintIn, db: AsyncSession = Depends(get_db)
) -> WorkItemOut:
    """Create and run automated backlog hygiene checks on a story or epic."""
    h_status, h_findings = evaluate_hygiene(
        assignee=payload.assignee,
        story_points=payload.story_points,
        acceptance_criteria=payload.acceptance_criteria,
        stale_days=payload.stale_days,
    )
    item = WorkItem(
        issue_key=payload.issue_key.strip().upper(),
        title=payload.title.strip(),
        team_name=payload.team_name.strip(),
        assignee=payload.assignee.strip() if payload.assignee else None,
        story_points=payload.story_points,
        acceptance_criteria=payload.acceptance_criteria.strip(),
        hygiene_status=h_status,
        hygiene_findings=h_findings,
        stale_days=payload.stale_days,
    )
    db.add(item)
    await db.flush()
    await record_audit_event(
        db,
        actor="ai-pm-backlog-linter",
        action="backlog_item_linted",
        entity_type="work_item",
        entity_id=item.id,
        summary=f"Linted {item.issue_key}: {h_status}",
    )
    await db.commit()
    await db.refresh(item)
    return WorkItemOut.model_validate(item)
