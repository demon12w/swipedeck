"""
FastAPI application factory.

Creates the app, wires up middleware, error handlers, DB lifecycle,
and the /healthz endpoint. Business route modules are registered here
as they are built in later phases.
"""

from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator
from typing import Any

import structlog
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.core.config import Settings, get_settings
from app.core.errors import DomainException, domain_exception_handler, unhandled_exception_handler
from app.core.logging import setup_logging
from app.core.middleware import setup_middleware
from app.db.base import close_db, setup_db


def create_app(settings: Settings | None = None) -> FastAPI:
    """
    Application factory pattern.
    Accepts optional settings override for testing.
    """
    if settings is None:
        settings = get_settings()

    # ── Logging (must be first — everything else logs) ───
    setup_logging(
        json_output=settings.app_env != "development",
        log_level="DEBUG" if settings.debug else "INFO",
    )

    logger = structlog.get_logger()

    # ── Lifespan: startup + shutdown ─────────────────────
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        # Startup
        setup_db(settings)
        await logger.info("app_startup", env=settings.app_env)
        yield
        # Shutdown
        await close_db()
        await logger.info("app_shutdown")

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url="/docs" if settings.app_env == "development" else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    # ── Middleware ────────────────────────────────────────
    setup_middleware(app, settings)

    # ── Error handlers ───────────────────────────────────
    app.add_exception_handler(DomainException, domain_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, unhandled_exception_handler)  # type: ignore[arg-type]

    # ── Health check ─────────────────────────────────────
    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, Any]:
        """
        Health check endpoint.
        Returns 200 if the app is running.
        DB health check will be added when DB is wired up.
        """
        return {"status": "ok", "version": "0.1.0"}

    # ── API routes ────────────────────────────────────────
    from app.api.v1.auth import router as auth_router
    from app.api.v1.profiles import router as profiles_router
    from app.api.v1.photos import router as photos_router
    from app.api.v1.discovery import router as discovery_router
    from app.api.v1.swipes import router as swipes_router
    from app.api.v1.matches import router as matches_router
    from app.api.v1.messages import router as messages_router
    from app.api.v1.blocks import router as blocks_router
    from app.api.v1.reports import router as reports_router

    for r in [
        auth_router, profiles_router, photos_router, discovery_router,
        swipes_router, matches_router, messages_router, blocks_router,
        reports_router,
    ]:
        app.include_router(r, prefix="/api/v1")

    return app


# Default app instance for uvicorn
app = create_app()
