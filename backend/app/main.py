"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import register_exception_handlers
from app.api.v1.router import api_router
from app.application.indexing import IndexingService, recover_interrupted_indexing
from app.infrastructure.chunking import TextChunker
from app.infrastructure.config import Settings, get_settings
from app.infrastructure.database import build_engine, build_session_factory
from app.infrastructure.embeddings import build_embedding_provider
from app.infrastructure.file_store import LocalFileStore
from app.infrastructure.indexing_store import SqlAlchemyIndexingStore
from app.infrastructure.loaders import build_source_loaders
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

        file_store = LocalFileStore(resolved_settings.upload_dir)
        app.state.file_store = file_store
        indexing_store = SqlAlchemyIndexingStore(session_factory)
        app.state.indexing_service = IndexingService(
            store=indexing_store,
            loaders=build_source_loaders(settings=resolved_settings, file_store=file_store),
            embedding_provider=build_embedding_provider(resolved_settings),
            chunker=TextChunker(
                chunk_size_tokens=resolved_settings.chunk_size_tokens,
                overlap_tokens=resolved_settings.chunk_overlap_tokens,
            ),
        )

        await recover_interrupted_indexing(indexing_store)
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
