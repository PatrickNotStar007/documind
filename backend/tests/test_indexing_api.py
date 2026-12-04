"""End-to-end source ingestion through the API with the fake embedding provider."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from io import BytesIO
from uuid import UUID

import pytest
from httpx import AsyncClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.config import Settings
from app.infrastructure.database import build_session_factory
from app.infrastructure.models import DocumentChunkModel, IndexVersionModel

MARKDOWN = b"""# Guide

This guide explains how to install and configure the example package.

## Install

Run the installer:

```bash
pip install example
```

## Configure

Set the documented options before starting the service.
"""


def _make_pdf(pages: list[str]) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for text in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


async def _create_technology(client: AsyncClient, *, slug: str = "fastapi") -> str:
    response = await client.post(
        "/api/v1/technologies",
        json={"name": slug.title(), "slug": slug},
    )
    assert response.status_code == 201
    technology_id: str = response.json()["id"]
    return technology_id


@pytest.mark.integration
async def test_uploaded_markdown_is_indexed_in_the_background(
    settings: Settings,
    client_factory: Callable[[Settings], AbstractAsyncContextManager[AsyncClient]],
    clean_database: str,
) -> None:
    enabled = settings.model_copy(update={"indexing_enabled": True})

    async with client_factory(enabled) as client:
        technology_id = await _create_technology(client)
        uploaded = await client.post(
            f"/api/v1/technologies/{technology_id}/sources/upload",
            files={"file": ("guide.md", MARKDOWN, "text/markdown")},
        )
        assert uploaded.status_code == 201
        source_id = uploaded.json()["id"]

        source = await client.get(f"/api/v1/sources/{source_id}")

    assert source.status_code == 200
    body = source.json()
    assert body["status"] == "ready"
    assert body["active_index_version_id"] is not None
    assert body["last_indexed_at"] is not None
    assert body["title"] == "Guide"


@pytest.mark.integration
async def test_uploaded_markdown_chunks_reach_pgvector_with_metadata(
    settings: Settings,
    client_factory: Callable[[Settings], AbstractAsyncContextManager[AsyncClient]],
    clean_database: str,
) -> None:
    enabled = settings.model_copy(update={"indexing_enabled": True})

    async with client_factory(enabled) as client:
        technology_id = await _create_technology(client)
        uploaded = await client.post(
            f"/api/v1/technologies/{technology_id}/sources/upload",
            files={"file": ("guide.md", MARKDOWN, "text/markdown")},
        )
        source_id = uploaded.json()["id"]
        source = (await client.get(f"/api/v1/sources/{source_id}")).json()

    version_id = UUID(source["active_index_version_id"])
    engine = create_async_engine(clean_database, poolclass=NullPool)
    session_factory = build_session_factory(engine)
    try:
        async with session_factory() as session:
            versions = list(
                (
                    await session.execute(
                        select(IndexVersionModel).where(IndexVersionModel.id == version_id)
                    )
                )
                .scalars()
                .all()
            )
            chunks = list(
                (
                    await session.execute(
                        select(DocumentChunkModel).where(
                            DocumentChunkModel.index_version_id == version_id
                        )
                    )
                )
                .scalars()
                .all()
            )
    finally:
        await engine.dispose()

    assert len(versions) == 1
    assert versions[0].chunk_count == len(chunks)
    assert chunks
    assert all(chunk.technology_id == UUID(technology_id) for chunk in chunks)
    assert all(chunk.content.strip() for chunk in chunks)
    assert all(len(chunk.embedding) == settings.embedding_dim for chunk in chunks)
    assert all(chunk.chunk_metadata["index_version_id"] == str(version_id) for chunk in chunks)
    assert any("heading" in chunk.chunk_metadata for chunk in chunks)
    assert len({chunk.chunk_index for chunk in chunks}) == len(chunks)


@pytest.mark.integration
async def test_uploaded_pdf_is_indexed_in_the_background(
    settings: Settings,
    client_factory: Callable[[Settings], AbstractAsyncContextManager[AsyncClient]],
    clean_database: str,
) -> None:
    enabled = settings.model_copy(update={"indexing_enabled": True})
    pdf = _make_pdf(["PDF ingestion page one", "PDF ingestion page two"])

    async with client_factory(enabled) as client:
        technology_id = await _create_technology(client)
        uploaded = await client.post(
            f"/api/v1/technologies/{technology_id}/sources/upload",
            files={"file": ("manual.pdf", pdf, "application/pdf")},
        )
        assert uploaded.status_code == 201
        source_id = uploaded.json()["id"]

        source = await client.get(f"/api/v1/sources/{source_id}")

    assert source.status_code == 200
    body = source.json()
    assert body["status"] == "ready"
    assert body["source_type"] == "pdf"
    assert body["active_index_version_id"] is not None


@pytest.mark.integration
async def test_manual_reindex_creates_a_new_active_version(
    settings: Settings,
    client_factory: Callable[[Settings], AbstractAsyncContextManager[AsyncClient]],
    clean_database: str,
) -> None:
    enabled = settings.model_copy(update={"indexing_enabled": True})

    async with client_factory(enabled) as client:
        technology_id = await _create_technology(client)
        uploaded = await client.post(
            f"/api/v1/technologies/{technology_id}/sources/upload",
            files={"file": ("guide.md", MARKDOWN, "text/markdown")},
        )
        source_id = uploaded.json()["id"]
        before = (await client.get(f"/api/v1/sources/{source_id}")).json()

        scheduled = await client.post(f"/api/v1/sources/{source_id}/reindex")
        assert scheduled.status_code == 202
        scheduled_body = scheduled.json()
        assert scheduled_body["version_status"] == "staging"
        assert scheduled_body["source_status"] == "processing"
        assert scheduled_body["index_version_id"] != before["active_index_version_id"]

        after = (await client.get(f"/api/v1/sources/{source_id}")).json()

    assert after["status"] == "ready"
    assert after["active_index_version_id"] == scheduled_body["index_version_id"]


@pytest.mark.integration
async def test_reindex_unknown_source_returns_not_found(
    client: AsyncClient,
    clean_database: str,
) -> None:
    response = await client.post("/api/v1/sources/00000000-0000-0000-0000-000000000000/reindex")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "INVALID_INPUT"


@pytest.mark.integration
async def test_reindex_is_rejected_when_indexing_is_disabled(
    client: AsyncClient,
    clean_database: str,
) -> None:
    technology_id = await _create_technology(client)
    uploaded = await client.post(
        f"/api/v1/technologies/{technology_id}/sources/upload",
        files={"file": ("guide.md", MARKDOWN, "text/markdown")},
    )
    source_id = uploaded.json()["id"]

    response = await client.post(f"/api/v1/sources/{source_id}/reindex")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INDEXING_FAILED"
