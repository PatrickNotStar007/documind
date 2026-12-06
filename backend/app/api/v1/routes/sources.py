"""Source endpoints (FR-02, FR-05): URLs, uploads and manual re-indexing."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)

from app.api.deps import (
    get_app_settings,
    get_file_store,
    get_indexing_service,
    get_source_repository,
    get_technology_repository,
    rate_limit_reindex,
    rate_limit_source_writes,
)
from app.api.schemas import (
    ErrorResponse,
    ReindexResponse,
    SourceResponse,
    SourceUrlCreate,
)
from app.application.indexing import IndexingService
from app.application.sources import (
    add_uploaded_source,
    add_url_source,
    get_source,
    list_technology_sources,
)
from app.domain.entities import SourceStatus
from app.domain.errors import AppError, ErrorCode
from app.domain.repositories import SourceRepository, TechnologyRepository
from app.domain.storage import FileStore
from app.infrastructure.config import Settings

router = APIRouter(tags=["sources"])

_NOT_FOUND = status.HTTP_404_NOT_FOUND


@router.get(
    "/technologies/{technology_id}/sources",
    response_model=list[SourceResponse],
    summary="List sources of a technology",
    responses={404: {"model": ErrorResponse, "description": "Unknown technology"}},
)
async def list_technology_sources_endpoint(
    technology_id: UUID,
    technologies: Annotated[TechnologyRepository, Depends(get_technology_repository)],
    sources: Annotated[SourceRepository, Depends(get_source_repository)],
) -> list[SourceResponse]:
    """Return sources of one technology with their current status."""
    found = await list_technology_sources(
        technology_id=technology_id,
        technologies=technologies,
        sources=sources,
    )
    if found is None:
        raise HTTPException(status_code=_NOT_FOUND)
    return [SourceResponse.model_validate(source) for source in found]


@router.get(
    "/sources/{source_id}",
    response_model=SourceResponse,
    summary="Get one source",
    responses={404: {"model": ErrorResponse, "description": "Unknown source"}},
)
async def read_source_endpoint(
    source_id: UUID,
    sources: Annotated[SourceRepository, Depends(get_source_repository)],
) -> SourceResponse:
    """Return source metadata and indexing status."""
    source = await get_source(source_id=source_id, sources=sources)
    if source is None:
        raise HTTPException(status_code=_NOT_FOUND)
    return SourceResponse.model_validate(source)


@router.post(
    "/technologies/{technology_id}/sources/url",
    response_model=SourceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a web documentation source",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid URL"},
        404: {"model": ErrorResponse, "description": "Unknown technology"},
    },
)
async def add_url_source_endpoint(
    technology_id: UUID,
    payload: SourceUrlCreate,
    background_tasks: BackgroundTasks,
    _rate_limit: Annotated[None, Depends(rate_limit_source_writes)],
    technologies: Annotated[TechnologyRepository, Depends(get_technology_repository)],
    sources: Annotated[SourceRepository, Depends(get_source_repository)],
    indexing: Annotated[IndexingService, Depends(get_indexing_service)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> SourceResponse:
    """Create a web source and schedule indexing in the background."""
    source = await add_url_source(
        technology_id=technology_id,
        url=payload.url,
        technologies=technologies,
        sources=sources,
    )
    if source is None:
        raise HTTPException(status_code=_NOT_FOUND)
    if settings.indexing_enabled:
        background_tasks.add_task(indexing.index_new_source, source.id)
    return SourceResponse.model_validate(source)


@router.post(
    "/technologies/{technology_id}/sources/upload",
    response_model=SourceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a PDF or Markdown source",
    responses={
        400: {"model": ErrorResponse, "description": "Empty or unreadable file"},
        404: {"model": ErrorResponse, "description": "Unknown technology"},
        413: {"model": ErrorResponse, "description": "File exceeds the configured limit"},
        415: {"model": ErrorResponse, "description": "Unsupported file type"},
    },
)
async def upload_source_endpoint(
    technology_id: UUID,
    background_tasks: BackgroundTasks,
    _rate_limit: Annotated[None, Depends(rate_limit_source_writes)],
    file: Annotated[UploadFile, File(description="PDF or Markdown document")],
    technologies: Annotated[TechnologyRepository, Depends(get_technology_repository)],
    sources: Annotated[SourceRepository, Depends(get_source_repository)],
    file_store: Annotated[FileStore, Depends(get_file_store)],
    indexing: Annotated[IndexingService, Depends(get_indexing_service)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> SourceResponse:
    """Validate, store and register an uploaded document; indexing runs in the background."""
    source = await add_uploaded_source(
        technology_id=technology_id,
        file_name=file.filename or "",
        stream=file,
        technologies=technologies,
        sources=sources,
        file_store=file_store,
        max_pdf_bytes=settings.upload_max_pdf_bytes,
        max_markdown_bytes=settings.upload_max_markdown_bytes,
    )
    if source is None:
        raise HTTPException(status_code=_NOT_FOUND)
    if settings.indexing_enabled:
        background_tasks.add_task(indexing.index_new_source, source.id)
    return SourceResponse.model_validate(source)


@router.post(
    "/sources/{source_id}/reindex",
    response_model=ReindexResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Re-index a source manually",
    responses={
        400: {"model": ErrorResponse, "description": "A run is already in progress"},
        404: {"model": ErrorResponse, "description": "Unknown source"},
        500: {"model": ErrorResponse, "description": "Indexing is disabled"},
    },
)
async def reindex_source_endpoint(
    source_id: UUID,
    background_tasks: BackgroundTasks,
    _rate_limit: Annotated[None, Depends(rate_limit_reindex)],
    sources: Annotated[SourceRepository, Depends(get_source_repository)],
    indexing: Annotated[IndexingService, Depends(get_indexing_service)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ReindexResponse:
    """Create a staging index version and run the pipeline in the background."""
    source = await get_source(source_id=source_id, sources=sources)
    if source is None:
        raise HTTPException(status_code=_NOT_FOUND)
    if not settings.indexing_enabled:
        raise AppError(ErrorCode.INDEXING_FAILED, "Indexing is disabled in this configuration.")

    version = await indexing.start_reindex(source_id)
    if version is None:
        raise HTTPException(status_code=_NOT_FOUND)
    background_tasks.add_task(indexing.run_prepared, source, version.id)
    return ReindexResponse(
        source_id=source.id,
        index_version_id=version.id,
        version_status=version.status,
        source_status=SourceStatus.PROCESSING,
    )
