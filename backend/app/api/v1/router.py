from fastapi import APIRouter

from app.api.v1.audit import router as audit_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.health import router as health_router
from app.backlog.router import router as backlog_router
from app.dependencies.router import router as dependencies_router
from app.digests.router import router as digests_router
from app.forecasting.router import router as forecasting_router
from app.workers.router import router as workers_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(dashboard_router)
api_v1_router.include_router(backlog_router)
api_v1_router.include_router(dependencies_router)
api_v1_router.include_router(forecasting_router)
api_v1_router.include_router(digests_router)
api_v1_router.include_router(audit_router)
api_v1_router.include_router(workers_router)
