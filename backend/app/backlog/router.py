import re
from datetime import datetime

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backlog.models import WorkItem
from app.core.audit import record_audit_event
from app.core.database import get_db
from app.dependencies.models import DependencyEdge
from app.dependencies.router import detect_cycles

router = APIRouter(prefix="/backlog", tags=["backlog"])
_BLOCKER_REF_RE = re.compile(r"(?:blocked\s+by|depends\s+on)\s+#(\d+)", flags=re.IGNORECASE)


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


class GitHubIssueSyncIn(BaseModel):
    number: int = Field(..., ge=1)
    title: str = Field(..., min_length=3, max_length=160)
    body: str = Field(default="")
    assignee: str | None = None
    labels: list[str] = Field(default_factory=list)
    story_points: int = Field(default=3, ge=1)
    stale_days: int = Field(default=0, ge=0)
    blocked_by: list[str] = Field(default_factory=list)


class GitHubBacklogSyncIn(BaseModel):
    repository: str = Field(..., min_length=3, max_length=160)
    team_name: str = Field(default="Core Platform", max_length=64)
    issues: list[GitHubIssueSyncIn] = Field(..., min_length=1, max_length=100)


class GitHubBacklogSyncOut(BaseModel):
    synced: int
    skipped_duplicates: int
    dependencies_created: int
    has_cycle: bool
    cycles: list[list[str]]
    critical_blockers: list[str]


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


def _normalize_issue_key(raw: str) -> str:
    cleaned = raw.strip().lstrip("#").upper()
    if cleaned.isdigit():
        return f"GH-{cleaned}"
    return cleaned


@router.post(
    "/sync/github",
    response_model=GitHubBacklogSyncOut,
    status_code=status.HTTP_201_CREATED,
)
async def sync_github_issues(
    payload: GitHubBacklogSyncIn, db: AsyncSession = Depends(get_db)
) -> GitHubBacklogSyncOut:
    """Sync GitHub Issues/Projects v2 items, lint hygiene, and update the blocker DAG."""
    existing_keys = set((await db.execute(select(WorkItem.issue_key))).scalars().all())
    existing_edges = {
        (e.upstream_key, e.downstream_key)
        for e in (await db.execute(select(DependencyEdge))).scalars().all()
    }

    synced = 0
    skipped = 0
    deps_created = 0

    for issue in payload.issues:
        issue_key = f"GH-{issue.number}"
        if issue_key in existing_keys:
            skipped += 1
        else:
            existing_keys.add(issue_key)
            h_status, h_findings = evaluate_hygiene(
                assignee=issue.assignee,
                story_points=issue.story_points,
                acceptance_criteria=issue.body,
                stale_days=issue.stale_days,
            )
            db.add(
                WorkItem(
                    issue_key=issue_key,
                    title=issue.title.strip(),
                    team_name=payload.team_name.strip(),
                    assignee=issue.assignee.strip() if issue.assignee else None,
                    story_points=issue.story_points,
                    acceptance_criteria=issue.body.strip(),
                    hygiene_status=h_status,
                    hygiene_findings=h_findings,
                    stale_days=issue.stale_days,
                )
            )
            synced += 1

        blockers = [_normalize_issue_key(b) for b in issue.blocked_by if b.strip()]
        for ref_num in _BLOCKER_REF_RE.findall(issue.body):
            ref_key = f"GH-{ref_num}"
            if ref_key not in blockers:
                blockers.append(ref_key)

        for upstream in blockers:
            pair = (upstream, issue_key)
            if upstream == issue_key or pair in existing_edges:
                continue
            existing_edges.add(pair)
            db.add(
                DependencyEdge(
                    upstream_key=upstream,
                    downstream_key=issue_key,
                    owner_team=payload.team_name.strip(),
                    risk_level="high",
                    notes=f"Synced blocker from {payload.repository}#{issue.number}",
                    status="blocked",
                )
            )
            deps_created += 1

    await db.flush()
    all_edges = list((await db.execute(select(DependencyEdge))).scalars().all())
    cycles = detect_cycles(all_edges)
    critical_blockers = sorted(
        {
            edge.upstream_key
            for edge in all_edges
            if edge.status == "blocked" and edge.risk_level in ("high", "critical")
        }
    )

    if synced > 0 or deps_created > 0:
        await record_audit_event(
            db,
            actor="ai-pm-github-sync",
            action="github_issues_synced",
            entity_type="backlog_sync",
            entity_id=payload.repository[:36],
            summary=(
                f"Synced {synced} GitHub issues ({skipped} duplicates skipped, "
                f"{deps_created} blocker edges created)"
            ),
            metadata={
                "repository": payload.repository,
                "synced": synced,
                "dependencies_created": deps_created,
                "has_cycle": len(cycles) > 0,
            },
        )
        await db.commit()

    return GitHubBacklogSyncOut(
        synced=synced,
        skipped_duplicates=skipped,
        dependencies_created=deps_created,
        has_cycle=len(cycles) > 0,
        cycles=cycles,
        critical_blockers=critical_blockers,
    )
