from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings, validate_production_security
from app.core.database import create_engine_and_sessionmaker, init_db
from app.core.llm import LLMRouter
from app.core.middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from app.core.seed import seed_demo_data
from app.core.telemetry import PMTelemetry, PrometheusTelemetryMiddleware, metrics_router
from app.workers.celery_app import configure_celery_eager


def create_app(settings_override: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application."""
    cfg = settings_override or get_settings()
    validate_production_security(cfg)
    if cfg.celery_task_always_eager:
        configure_celery_eager(True)

    engine, session_factory = create_engine_and_sessionmaker(cfg.database_url)
    llm_router = LLMRouter(cfg)
    telemetry = PMTelemetry()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await init_db(engine)
        if cfg.auto_seed_demo_data and cfg.app_env.strip().lower() != "production":
            await seed_demo_data(session_factory, cfg)
        try:
            yield
        finally:
            await engine.dispose()

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description=(
            "Open-source, self-hosted AI project and program manager for backlog hygiene "
            "linting, cross-team dependency risk analysis, P50/P85/P95 delivery forecasting, "
            "HITL-gated stakeholder status digests, Celery Beat sweeps, and Prometheus metrics."
        ),
        lifespan=lifespan,
    )
    application.state.settings = cfg
    application.state.engine = engine
    application.state.session_factory = session_factory
    application.state.llm_router = llm_router
    application.state.telemetry = telemetry

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(RateLimitMiddleware, settings=cfg)
    application.add_middleware(SecurityHeadersMiddleware, settings=cfg)
    application.add_middleware(PrometheusTelemetryMiddleware, telemetry=telemetry)

    application.include_router(metrics_router)
    application.include_router(api_v1_router, prefix=cfg.api_v1_prefix)
    return application


app = create_app()
