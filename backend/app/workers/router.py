import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_app_settings, get_db
from app.core.telemetry import PMTelemetry
from app.workers.celery_app import BEAT_TASK_SPECS, celery_app
from app.workers.tasks import ASYNC_SWEEP_RUNNERS, CELERY_TASKS

router = APIRouter(prefix="/workers", tags=["workers"])

_SPEC_BY_KEY = {spec.task_key: spec for spec in BEAT_TASK_SPECS}


class WorkerScheduleOut(BaseModel):
    task_key: str
    beat_name: str
    celery_task_name: str
    cron_expression: str
    description: str
    always_eager: bool


class WorkerSchedulesResponse(BaseModel):
    broker_url: str
    always_eager: bool
    schedules: list[WorkerScheduleOut]


class WorkerRunOut(BaseModel):
    task_key: str
    celery_task_name: str
    execution_mode: str
    status: str
    task_id: str
    triggered_by: str
    role: str
    result: dict[str, Any]


def require_worker_admin_role(
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
    settings: Settings = Depends(get_app_settings),
) -> str:
    """Enforce RBAC role validation before allowing manual worker task dispatch."""
    if not x_user_role or not x_user_role.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-User-Role header required for RBAC-protected worker dispatch.",
        )
    normalized_role = x_user_role.strip().lower()
    allowed = settings.allowed_worker_roles
    if normalized_role not in allowed:
        allowed_csv = ", ".join(sorted(allowed))
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Role '{normalized_role}' is not authorized to dispatch worker sweeps; "
                f"requires one of: {allowed_csv}."
            ),
        )
    return normalized_role


@router.get("/schedules", response_model=WorkerSchedulesResponse)
async def list_worker_schedules(
    settings: Settings = Depends(get_app_settings),
) -> WorkerSchedulesResponse:
    """List configured Celery Beat periodic sweeps and execution settings."""
    always_eager = bool(settings.celery_task_always_eager or celery_app.conf.task_always_eager)
    return WorkerSchedulesResponse(
        broker_url=str(celery_app.conf.broker_url or settings.resolved_celery_broker_url),
        always_eager=always_eager,
        schedules=[
            WorkerScheduleOut(
                task_key=spec.task_key,
                beat_name=spec.beat_name,
                celery_task_name=spec.celery_task_name,
                cron_expression=spec.cron_expression,
                description=spec.description,
                always_eager=always_eager,
            )
            for spec in BEAT_TASK_SPECS
        ],
    )


@router.post("/tasks/{task_key}/run", response_model=WorkerRunOut)
async def trigger_worker_task(
    task_key: str,
    request: Request,
    mode: Literal["auto", "inline", "eager", "async"] = Query(default="auto"),
    role: str = Depends(require_worker_admin_role),
    x_actor: str | None = Header(default=None, alias="X-Actor"),
    settings: Settings = Depends(get_app_settings),
    db: AsyncSession = Depends(get_db),
) -> WorkerRunOut:
    """Trigger a scheduled PMO worker sweep manually (RBAC-protected)."""
    spec = _SPEC_BY_KEY.get(task_key)
    if spec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown worker task_key '{task_key}'.",
        )

    actor = x_actor.strip() if x_actor and x_actor.strip() else f"rbac:{role}"
    telemetry: PMTelemetry = request.app.state.telemetry
    celery_task = CELERY_TASKS[task_key]
    inline_runner = ASYNC_SWEEP_RUNNERS[task_key]

    eager_enabled = bool(settings.celery_task_always_eager or celery_app.conf.task_always_eager)
    is_in_memory_db = ":memory:" in settings.database_url

    resolved_mode = mode
    if mode == "auto":
        if eager_enabled and not is_in_memory_db:
            resolved_mode = "eager"
        elif eager_enabled or settings.app_env.strip().lower() == "test":
            resolved_mode = "inline"
        else:
            resolved_mode = "async"

    try:
        if resolved_mode == "inline" or (resolved_mode == "eager" and is_in_memory_db):
            result = await inline_runner(db, actor=actor)
            task_id = str(uuid.uuid4())
            telemetry.record_worker_run(task_key, "success")
            return WorkerRunOut(
                task_key=task_key,
                celery_task_name=spec.celery_task_name,
                execution_mode="inline",
                status="completed",
                task_id=task_id,
                triggered_by=actor,
                role=role,
                result=result,
            )

        if resolved_mode == "eager":
            async_res = celery_task.apply(
                kwargs={"database_url": settings.database_url, "actor": actor}
            )
            eager_result = async_res.get()
            telemetry.record_worker_run(task_key, "success")
            return WorkerRunOut(
                task_key=task_key,
                celery_task_name=spec.celery_task_name,
                execution_mode="eager",
                status="completed",
                task_id=str(async_res.id),
                triggered_by=actor,
                role=role,
                result=eager_result,
            )

        queued_res = celery_task.delay(database_url=settings.database_url, actor=actor)
        telemetry.record_worker_run(task_key, "queued")
        return WorkerRunOut(
            task_key=task_key,
            celery_task_name=spec.celery_task_name,
            execution_mode="async",
            status="queued",
            task_id=str(queued_res.id),
            triggered_by=actor,
            role=role,
            result={"queued": True},
        )
    except Exception:
        telemetry.record_worker_run(task_key, "error")
        raise
