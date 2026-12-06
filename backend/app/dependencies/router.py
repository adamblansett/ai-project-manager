from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.dependencies.models import DependencyEdge

router = APIRouter(prefix="/dependencies", tags=["dependencies"])


class DependencyEdgeOut(BaseModel):
    id: str
    upstream_key: str
    downstream_key: str
    owner_team: str
    risk_level: str
    notes: str
    status: str
    created_at: datetime


class DependencyRiskOut(BaseModel):
    total_edges: int
    blocked_edges: int
    has_cycle: bool
    cycles: list[list[str]]
    critical_blockers: list[str]


def detect_cycles(edges: list[DependencyEdge]) -> list[list[str]]:
    """Detect directed cycles in the active cross-team dependency graph."""
    graph: dict[str, list[str]] = {}
    for edge in edges:
        graph.setdefault(edge.upstream_key, []).append(edge.downstream_key)

    visiting: set[str] = set()
    visited: set[str] = set()
    cycles: list[list[str]] = []

    def dfs(node: str, path: list[str]) -> None:
        visiting.add(node)
        for nxt in graph.get(node, []):
            if nxt in visiting and nxt in path:
                idx = path.index(nxt)
                cycles.append([*path[idx:], nxt])
            elif nxt not in visited:
                dfs(nxt, [*path, nxt])
        visiting.remove(node)
        visited.add(node)

    for start in list(graph):
        if start not in visited:
            dfs(start, [start])
    return cycles


@router.get("", response_model=list[DependencyEdgeOut])
async def list_dependencies(db: AsyncSession = Depends(get_db)) -> list[DependencyEdgeOut]:
    """List cross-team dependency links."""
    rows = (
        (await db.execute(select(DependencyEdge).order_by(DependencyEdge.created_at.desc())))
        .scalars()
        .all()
    )
    return [
        DependencyEdgeOut(
            id=r.id,
            upstream_key=r.upstream_key,
            downstream_key=r.downstream_key,
            owner_team=r.owner_team,
            risk_level=r.risk_level,
            notes=r.notes,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/risks", response_model=DependencyRiskOut)
async def analyze_dependency_risks(db: AsyncSession = Depends(get_db)) -> DependencyRiskOut:
    """Analyze dependency graph for blocked chains and circular dependencies."""
    edges = list((await db.execute(select(DependencyEdge))).scalars().all())
    cycles = detect_cycles(edges)
    blocked = [e for e in edges if e.status == "blocked"]
    blockers = sorted({e.upstream_key for e in blocked if e.risk_level in ("high", "critical")})
    return DependencyRiskOut(
        total_edges=len(edges),
        blocked_edges=len(blocked),
        has_cycle=len(cycles) > 0,
        cycles=cycles,
        critical_blockers=blockers,
    )
