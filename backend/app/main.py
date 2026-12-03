"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import register_exception_handlers
from app.api.v1.router import api_router
from app.infrastructure.config import Settings, get_settings
from app.infrastructure.database import build_engine, build_session_factory
from app.infrastructure.seed import seed_catalog_at_startup


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the ASGI application.

    ``settings`` is injectable so tests can point the app at a test database.
    """
    resolved_settings = settings if settings is not None else get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(resolved_settings)
        app.state.engine = engine
        session_factory = build_session_factory(engine)
        app.state.session_factory = session_factory
        await seed_catalog_at_startup(
            session_factory,
            resolved_settings.seed_technologies_path,
        )
        try:
            yield
        finally:
            await engine.dispose()

    application = FastAPI(
        title="DocuMind API",
        version=resolved_settings.app_version,
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    register_exception_handlers(application)
    application.include_router(api_router, prefix="/api/v1")
    return application


app = create_app()
