"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import register_exception_handlers
from app.api.middleware import BodySizeLimitMiddleware
from app.api.v1.router import api_router
from app.application.answering import AnswerService
from app.application.indexing import IndexingService, recover_interrupted_indexing
from app.application.retrieval import RetrievalService
from app.infrastructure.chunking import TextChunker
from app.infrastructure.config import Settings, get_settings
from app.infrastructure.database import (
    build_engine,
    build_session_factory,
    verify_vector_dimension,
)
from app.infrastructure.embeddings import build_embedding_provider
from app.infrastructure.file_store import LocalFileStore
from app.infrastructure.indexing_store import SqlAlchemyIndexingStore
from app.infrastructure.llm import build_llm_provider
from app.infrastructure.loaders import build_source_loaders
from app.infrastructure.rate_limit import InMemoryRateLimiter
from app.infrastructure.retrieval_store import SqlAlchemyRetrievalStore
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
        app.state.rate_limiter = InMemoryRateLimiter()
        embedding_provider = build_embedding_provider(resolved_settings)
        app.state.embedding_provider = embedding_provider
        # The provider validates EMBEDDING_DIM against the known model; this check
        # catches a column left at the old width by an unapplied migration.
        await verify_vector_dimension(session_factory, embedding_provider.dimension)

        indexing_store = SqlAlchemyIndexingStore(session_factory)
        app.state.indexing_service = IndexingService(
            store=indexing_store,
            loaders=build_source_loaders(settings=resolved_settings, file_store=file_store),
            embedding_provider=embedding_provider,
            chunker=TextChunker(
                chunk_size_tokens=resolved_settings.chunk_size_tokens,
                overlap_tokens=resolved_settings.chunk_overlap_tokens,
            ),
        )
        retrieval_service = RetrievalService(
            store=SqlAlchemyRetrievalStore(session_factory),
            embedding_provider=embedding_provider,
            top_k=resolved_settings.retrieval_top_k,
            min_score=resolved_settings.retrieval_min_score,
        )
        app.state.retrieval_service = retrieval_service

        llm_provider = build_llm_provider(resolved_settings)
        app.state.llm_provider = llm_provider
        app.state.answer_service = AnswerService(
            retrieval=retrieval_service,
            llm_provider=llm_provider,
            request_timeout_seconds=resolved_settings.llm_request_timeout_seconds,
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
    application.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=resolved_settings.max_request_body_bytes,
    )
    application.include_router(api_router, prefix="/api/v1")
    return application


app = create_app()
