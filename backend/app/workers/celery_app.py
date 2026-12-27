from dataclasses import dataclass
from typing import Any

from celery import Celery
from celery.schedules import crontab

from app.core.config import Settings, get_settings


@dataclass(frozen=True)
class ScheduledTaskSpec:
    """Declarative specification for a Celery Beat periodic PMO sweep."""

    task_key: str
    beat_name: str
    celery_task_name: str
    cron_expression: str
    schedule: Any
    description: str


BEAT_TASK_SPECS: tuple[ScheduledTaskSpec, ...] = (
    ScheduledTaskSpec(
        task_key="backlog_hygiene_sweep",
        beat_name="pm-backlog-hygiene-sweep",
        celery_task_name="app.workers.tasks.backlog_hygiene_sweep",
        cron_expression="*/30 * * * *",
        schedule=crontab(minute="*/30"),
        description=(
            "Periodic backlog hygiene & missing-acceptance-criteria lint sweep across work items."
        ),
    ),
    ScheduledTaskSpec(
        task_key="dependency_cycle_sweep",
        beat_name="pm-dependency-cycle-sweep",
        celery_task_name="app.workers.tasks.dependency_cycle_sweep",
        cron_expression="*/15 * * * *",
        schedule=crontab(minute="*/15"),
        description=(
            "Cross-team dependency graph sweep for circular dependencies and critical blockers."
        ),
    ),
    ScheduledTaskSpec(
        task_key="forecast_refresh_sweep",
        beat_name="pm-forecast-refresh-sweep",
        celery_task_name="app.workers.tasks.forecast_refresh_sweep",
        cron_expression="0 * * * *",
        schedule=crontab(minute="0"),
        description=(
            "Empirical P50/P85/P95 sprint delivery forecast refresh from historical velocities."
        ),
    ),
    ScheduledTaskSpec(
        task_key="audit_chain_verify_sweep",
        beat_name="pm-audit-chain-verify-sweep",
        celery_task_name="app.workers.tasks.audit_chain_verify_sweep",
        cron_expression="*/10 * * * *",
        schedule=crontab(minute="*/10"),
        description=(
            "Cryptographic SHA-256 hash-chain verification sweep over the PMO audit ledger."
        ),
    ),
)


def build_beat_schedule() -> dict[str, dict[str, Any]]:
    """Construct the Celery Beat schedule dictionary from declarative task specs."""
    return {
        spec.beat_name: {
            "task": spec.celery_task_name,
            "schedule": spec.schedule,
            "kwargs": {"actor": "celery-beat"},
        }
        for spec in BEAT_TASK_SPECS
    }


def build_celery_app(settings: Settings | None = None) -> Celery:
    """Create and configure the Celery application for workers and Celery Beat."""
    cfg = settings or get_settings()
    app = Celery(
        "ai_project_manager",
        broker=cfg.resolved_celery_broker_url,
        backend=cfg.resolved_celery_result_backend,
        include=["app.workers.tasks"],
    )
    app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_always_eager=cfg.celery_task_always_eager,
        task_eager_propagates=True,
        broker_connection_retry_on_startup=True,
        beat_schedule=build_beat_schedule(),
    )
    return app


celery_app = build_celery_app()


def configure_celery_eager(eager: bool = True) -> None:
    """Toggle Celery eager execution for offline tests without a live Redis broker."""
    celery_app.conf.task_always_eager = eager
    celery_app.conf.task_eager_propagates = eager
    if eager:
        celery_app.conf.broker_url = "memory://"
        celery_app.conf.result_backend = "cache+memory://"
