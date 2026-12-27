import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backlog.models import WorkItem
from app.backlog.router import evaluate_hygiene
from app.core.audit import record_audit_event, verify_audit_chain
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker, init_db
from app.dependencies.models import DependencyEdge
from app.dependencies.router import detect_cycles
from app.forecasting.models import DeliveryForecast, SprintVelocity
from app.forecasting.router import compute_percentiles
from app.workers.celery_app import celery_app

AsyncSweepFn = Callable[..., Awaitable[dict[str, Any]]]


async def run_backlog_hygiene_sweep(
    db: AsyncSession,
    *,
    actor: str = "celery-beat",
) -> dict[str, Any]:
    """Sweep all work items for missing acceptance criteria, oversizing, and staleness."""
    items = list((await db.execute(select(WorkItem))).scalars().all())
    flagged_count = 0
    clean_count = 0
    missing_ac_count = 0
    oversized_count = 0
    stale_count = 0
    updated_count = 0

    for item in items:
        if len(item.acceptance_criteria.strip()) < 10:
            missing_ac_count += 1
        if item.story_points > 8:
            oversized_count += 1
        if item.stale_days >= 14:
            stale_count += 1

        new_status, new_findings = evaluate_hygiene(
            assignee=item.assignee,
            story_points=item.story_points,
            acceptance_criteria=item.acceptance_criteria,
            stale_days=item.stale_days,
        )
        if item.hygiene_status != new_status or item.hygiene_findings != new_findings:
            item.hygiene_status = new_status
            item.hygiene_findings = new_findings
            updated_count += 1

        if new_status == "flagged":
            flagged_count += 1
        else:
            clean_count += 1

    result: dict[str, Any] = {
        "task_key": "backlog_hygiene_sweep",
        "total_scanned": len(items),
        "clean_count": clean_count,
        "flagged_count": flagged_count,
        "missing_acceptance_criteria_count": missing_ac_count,
        "oversized_count": oversized_count,
        "stale_count": stale_count,
        "updated_count": updated_count,
    }
    await record_audit_event(
        db,
        actor=actor,
        action="worker_backlog_hygiene_sweep",
        entity_type="worker_sweep",
        entity_id="backlog_hygiene_sweep",
        summary=(
            f"Swept {len(items)} work items: {flagged_count} flagged, "
            f"{missing_ac_count} missing acceptance criteria, {updated_count} updated."
        ),
        metadata=result,
    )
    await db.commit()
    return result


async def run_dependency_cycle_sweep(
    db: AsyncSession,
    *,
    actor: str = "celery-beat",
) -> dict[str, Any]:
    """Sweep the cross-team dependency DAG for circular chains and critical blockers."""
    edges = list((await db.execute(select(DependencyEdge))).scalars().all())
    cycles = detect_cycles(edges)
    blocked = [edge for edge in edges if edge.status == "blocked"]
    critical_blockers = sorted(
        {edge.upstream_key for edge in blocked if edge.risk_level in ("high", "critical")}
    )

    result: dict[str, Any] = {
        "task_key": "dependency_cycle_sweep",
        "total_edges": len(edges),
        "blocked_edges": len(blocked),
        "has_cycle": len(cycles) > 0,
        "cycle_count": len(cycles),
        "cycles": cycles,
        "critical_blockers": critical_blockers,
    }
    await record_audit_event(
        db,
        actor=actor,
        action="worker_dependency_cycle_sweep",
        entity_type="worker_sweep",
        entity_id="dependency_cycle_sweep",
        summary=(
            f"Analyzed {len(edges)} dependency edges: {len(blocked)} blocked, "
            f"{len(cycles)} cycle(s), {len(critical_blockers)} critical blocker(s)."
        ),
        metadata={
            "total_edges": len(edges),
            "blocked_edges": len(blocked),
            "has_cycle": len(cycles) > 0,
            "cycle_count": len(cycles),
            "critical_blockers": critical_blockers,
        },
    )
    await db.commit()
    return result


async def run_forecast_refresh_sweep(
    db: AsyncSession,
    *,
    actor: str = "celery-beat",
) -> dict[str, Any]:
    """Recompute empirical P50/P85/P95 sprint delivery forecasts from historical velocities."""
    velocities = [
        v.completed_points for v in (await db.execute(select(SprintVelocity))).scalars().all()
    ]
    forecasts = list((await db.execute(select(DeliveryForecast))).scalars().all())
    min_velocity = min((v for v in velocities if v > 0), default=24)

    refreshed_snapshots: list[dict[str, Any]] = []
    if not forecasts:
        work_items = list((await db.execute(select(WorkItem))).scalars().all())
        total_points = sum(item.story_points for item in work_items)
        if total_points > 0:
            p50, p85, p95 = compute_percentiles(total_points, velocities)
            baseline = DeliveryForecast(
                initiative_name="Active Backlog Portfolio",
                remaining_points=total_points,
                p50_sprints=p50,
                p85_sprints=p85,
                p95_sprints=p95,
                confidence_notes=(
                    f"Auto-generated from {len(velocities)} sprints (min={min_velocity} pts)."
                ),
            )
            db.add(baseline)
            forecasts = [baseline]

    for forecast in forecasts:
        p50, p85, p95 = compute_percentiles(forecast.remaining_points, velocities)
        forecast.p50_sprints = p50
        forecast.p85_sprints = p85
        forecast.p95_sprints = p95
        forecast.confidence_notes = (
            f"Refreshed from {len(velocities)} sprints (min={min_velocity} pts)."
        )
        refreshed_snapshots.append(
            {
                "initiative_name": forecast.initiative_name,
                "remaining_points": forecast.remaining_points,
                "p50_sprints": p50,
                "p85_sprints": p85,
                "p95_sprints": p95,
            }
        )

    await db.flush()
    result: dict[str, Any] = {
        "task_key": "forecast_refresh_sweep",
        "velocity_samples": len(velocities),
        "refreshed_count": len(refreshed_snapshots),
        "forecasts": refreshed_snapshots,
    }
    await record_audit_event(
        db,
        actor=actor,
        action="worker_forecast_refresh_sweep",
        entity_type="worker_sweep",
        entity_id="forecast_refresh_sweep",
        summary=(
            f"Refreshed {len(refreshed_snapshots)} P50/P85/P95 forecast(s) from "
            f"{len(velocities)} velocity samples."
        ),
        metadata={
            "velocity_samples": len(velocities),
            "refreshed_count": len(refreshed_snapshots),
        },
    )
    await db.commit()
    return result


async def run_audit_chain_verify_sweep(
    db: AsyncSession,
    *,
    actor: str = "celery-beat",
) -> dict[str, Any]:
    """Verify SHA-256 hash-chain integrity across all persisted PMO audit entries."""
    verification = await verify_audit_chain(db)
    result: dict[str, Any] = {
        "task_key": "audit_chain_verify_sweep",
        "valid": bool(verification["valid"]),
        "total_entries": int(verification["total_entries"]),
        "latest_hash": verification["latest_hash"],
        "broken_at_sequence": verification["broken_at_sequence"],
    }
    if result["valid"]:
        await record_audit_event(
            db,
            actor=actor,
            action="worker_audit_chain_verified",
            entity_type="audit_chain",
            entity_id="audit_chain_verify_sweep",
            summary=(
                f"Verified SHA-256 audit chain integrity across "
                f"{result['total_entries']} persisted entries."
            ),
            metadata={"verified_entries": result["total_entries"]},
        )
        await db.commit()
    return result


def _run_coroutine_sync(
    coro_factory: Callable[[], Coroutine[Any, Any, dict[str, Any]]],
) -> dict[str, Any]:
    """Execute an async coroutine safely from sync Celery task code, even inside a running loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro_factory())).result()


def _execute_sweep_sync(
    runner: AsyncSweepFn,
    *,
    database_url: str | None = None,
    actor: str = "celery-beat",
) -> dict[str, Any]:
    resolved_url = database_url or get_settings().database_url

    async def _run() -> dict[str, Any]:
        engine, session_factory = create_engine_and_sessionmaker(resolved_url)
        try:
            await init_db(engine)
            async with session_factory() as db:
                return await runner(db, actor=actor)
        finally:
            await engine.dispose()

    return _run_coroutine_sync(_run)


@celery_app.task(name="app.workers.tasks.backlog_hygiene_sweep")
def backlog_hygiene_sweep_task(
    *,
    database_url: str | None = None,
    actor: str = "celery-beat",
) -> dict[str, Any]:
    """Celery task: periodic backlog hygiene & missing-acceptance-criteria lint sweep."""
    return _execute_sweep_sync(run_backlog_hygiene_sweep, database_url=database_url, actor=actor)


@celery_app.task(name="app.workers.tasks.dependency_cycle_sweep")
def dependency_cycle_sweep_task(
    *,
    database_url: str | None = None,
    actor: str = "celery-beat",
) -> dict[str, Any]:
    """Celery task: periodic cross-team dependency cycle & blocker detection sweep."""
    return _execute_sweep_sync(run_dependency_cycle_sweep, database_url=database_url, actor=actor)


@celery_app.task(name="app.workers.tasks.forecast_refresh_sweep")
def forecast_refresh_sweep_task(
    *,
    database_url: str | None = None,
    actor: str = "celery-beat",
) -> dict[str, Any]:
    """Celery task: periodic empirical P50/P85/P95 sprint delivery forecast refresh."""
    return _execute_sweep_sync(run_forecast_refresh_sweep, database_url=database_url, actor=actor)


@celery_app.task(name="app.workers.tasks.audit_chain_verify_sweep")
def audit_chain_verify_sweep_task(
    *,
    database_url: str | None = None,
    actor: str = "celery-beat",
) -> dict[str, Any]:
    """Celery task: periodic SHA-256 audit hash-chain integrity verification."""
    return _execute_sweep_sync(run_audit_chain_verify_sweep, database_url=database_url, actor=actor)


ASYNC_SWEEP_RUNNERS: dict[str, AsyncSweepFn] = {
    "backlog_hygiene_sweep": run_backlog_hygiene_sweep,
    "dependency_cycle_sweep": run_dependency_cycle_sweep,
    "forecast_refresh_sweep": run_forecast_refresh_sweep,
    "audit_chain_verify_sweep": run_audit_chain_verify_sweep,
}

CELERY_TASKS: dict[str, Any] = {
    "backlog_hygiene_sweep": backlog_hygiene_sweep_task,
    "dependency_cycle_sweep": dependency_cycle_sweep_task,
    "forecast_refresh_sweep": forecast_refresh_sweep_task,
    "audit_chain_verify_sweep": audit_chain_verify_sweep_task,
}
