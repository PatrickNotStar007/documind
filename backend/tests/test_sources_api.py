"""Source endpoints (FR-02): statuses, technology binding and upload validation."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

import pytest
from httpx import AsyncClient

from app.infrastructure.config import Settings

UNKNOWN_ID = "00000000-0000-0000-0000-000000000000"
PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
MARKDOWN_BYTES = b"# Guide\n\nBody text\n"


async def _create_technology(client: AsyncClient, *, slug: str = "fastapi") -> str:
    response = await client.post(
        "/api/v1/technologies",
        json={"name": slug.title(), "slug": slug},
    )
    assert response.status_code == 201
    technology_id: str = response.json()["id"]
    return technology_id


@pytest.mark.integration
async def test_url_source_is_pending_and_bound_to_technology(
    client: AsyncClient,
    clean_database: str,
) -> None:
    technology_id = await _create_technology(client, slug="fastapi")
    other_id = await _create_technology(client, slug="postgresql")

    created = await client.post(
        f"/api/v1/technologies/{technology_id}/sources/url",
        json={"url": "https://fastapi.tiangolo.com/tutorial/"},
    )

    assert created.status_code == 201
    body = created.json()
    assert body["technology_id"] == technology_id
    assert body["source_type"] == "web"
    assert body["status"] == "pending"
    assert body["source_url"] == "https://fastapi.tiangolo.com/tutorial/"
    assert body["file_name"] is None

    own_sources = await client.get(f"/api/v1/technologies/{technology_id}/sources")
    other_sources = await client.get(f"/api/v1/technologies/{other_id}/sources")
    assert [source["id"] for source in own_sources.json()] == [body["id"]]
    assert other_sources.json() == []

    single = await client.get(f"/api/v1/sources/{body['id']}")
    assert single.status_code == 200
    assert single.json()["id"] == body["id"]
    assert single.json()["status"] == "pending"


@pytest.mark.integration
async def test_unknown_technology_returns_not_found(
    client: AsyncClient,
    clean_database: str,
) -> None:
    listed = await client.get(f"/api/v1/technologies/{UNKNOWN_ID}/sources")
    created = await client.post(
        f"/api/v1/technologies/{UNKNOWN_ID}/sources/url",
        json={"url": "https://example.org/docs"},
    )

    for response in (listed, created):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "INVALID_INPUT"


@pytest.mark.integration
async def test_url_source_requires_http_scheme(
    client: AsyncClient,
    clean_database: str,
) -> None:
    technology_id = await _create_technology(client)

    response = await client.post(
        f"/api/v1/technologies/{technology_id}/sources/url",
        json={"url": "ftp://example.org/docs"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "URL_NOT_ALLOWED"


@pytest.mark.integration
async def test_markdown_upload_is_stored(
    client: AsyncClient,
    clean_database: str,
    settings: Settings,
) -> None:
    technology_id = await _create_technology(client)

    response = await client.post(
        f"/api/v1/technologies/{technology_id}/sources/upload",
        files={"file": ("guide.md", MARKDOWN_BYTES, "text/markdown")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["source_type"] == "markdown"
    assert body["status"] == "pending"
    assert body["file_name"] == "guide.md"

    stored = list(settings.upload_dir.glob("*.md"))
    assert len(stored) == 1
    assert stored[0].read_bytes() == MARKDOWN_BYTES


@pytest.mark.integration
async def test_pdf_upload_is_stored(
    client: AsyncClient,
    clean_database: str,
    settings: Settings,
) -> None:
    technology_id = await _create_technology(client)

    response = await client.post(
        f"/api/v1/technologies/{technology_id}/sources/upload",
        files={"file": ("guide.PDF", PDF_BYTES, "application/pdf")},
    )

    assert response.status_code == 201
    assert response.json()["source_type"] == "pdf"
    assert response.json()["file_name"] == "guide.PDF"
    assert len(list(settings.upload_dir.glob("*.pdf"))) == 1


@pytest.mark.integration
async def test_renamed_executable_is_rejected(
    client: AsyncClient,
    clean_database: str,
    settings: Settings,
) -> None:
    technology_id = await _create_technology(client)

    response = await client.post(
        f"/api/v1/technologies/{technology_id}/sources/upload",
        files={"file": ("setup.pdf", b"MZ\x90\x00\x03\x00\x00\x00", "application/pdf")},
    )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    assert list(settings.upload_dir.glob("*")) == []


@pytest.mark.integration
async def test_unsupported_extension_is_rejected(
    client: AsyncClient,
    clean_database: str,
) -> None:
    technology_id = await _create_technology(client)

    response = await client.post(
        f"/api/v1/technologies/{technology_id}/sources/upload",
        files={"file": ("setup.exe", b"MZ\x90\x00", "application/octet-stream")},
    )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"


@pytest.mark.integration
async def test_empty_upload_is_rejected(client: AsyncClient, clean_database: str) -> None:
    technology_id = await _create_technology(client)

    response = await client.post(
        f"/api/v1/technologies/{technology_id}/sources/upload",
        files={"file": ("empty.md", b"", "text/markdown")},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_INPUT"


@pytest.mark.integration
async def test_upload_over_the_limit_is_rejected(
    settings: Settings,
    client_factory: Callable[[Settings], AbstractAsyncContextManager[AsyncClient]],
    clean_database: str,
) -> None:
    limited_settings = settings.model_copy(update={"upload_max_markdown_bytes": 8})

    async with client_factory(limited_settings) as limited_client:
        technology_id = await _create_technology(limited_client)
        response = await limited_client.post(
            f"/api/v1/technologies/{technology_id}/sources/upload",
            files={"file": ("guide.md", b"# " + b"x" * 30, "text/markdown")},
        )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert list(limited_settings.upload_dir.glob("*")) == []


@pytest.mark.integration
async def test_upload_to_unknown_technology_returns_not_found(
    client: AsyncClient,
    clean_database: str,
    settings: Settings,
) -> None:
    response = await client.post(
        f"/api/v1/technologies/{UNKNOWN_ID}/sources/upload",
        files={"file": ("guide.md", MARKDOWN_BYTES, "text/markdown")},
    )

    assert response.status_code == 404
    assert list(settings.upload_dir.glob("*")) == []
