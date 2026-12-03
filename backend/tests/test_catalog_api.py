"""Technology catalog API (FR-01)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.integration
async def test_empty_catalog_returns_an_empty_list(
    client: AsyncClient,
    clean_database: str,
) -> None:
    response = await client.get("/api/v1/technologies")

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.integration
async def test_create_and_list_technology(client: AsyncClient, clean_database: str) -> None:
    created = await client.post(
        "/api/v1/technologies",
        json={"name": "FastAPI", "slug": "fastapi", "description": "Web framework"},
    )

    assert created.status_code == 201
    body = created.json()
    assert body["slug"] == "fastapi"
    assert body["name"] == "FastAPI"
    assert body["description"] == "Web framework"

    listed = await client.get("/api/v1/technologies")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [body["id"]]


@pytest.mark.integration
async def test_slug_is_normalised(client: AsyncClient, clean_database: str) -> None:
    response = await client.post(
        "/api/v1/technologies",
        json={"name": "  React  ", "slug": "  React "},
    )

    assert response.status_code == 201
    assert response.json()["slug"] == "react"
    assert response.json()["name"] == "React"


@pytest.mark.integration
async def test_duplicate_slug_is_rejected(client: AsyncClient, clean_database: str) -> None:
    payload = {"name": "FastAPI", "slug": "fastapi"}
    first = await client.post("/api/v1/technologies", json=payload)
    second = await client.post(
        "/api/v1/technologies",
        json={"name": "FastAPI docs", "slug": "fastapi"},
    )

    assert first.status_code == 201
    assert second.status_code == 400
    assert second.json()["error"]["code"] == "INVALID_INPUT"


@pytest.mark.integration
async def test_invalid_slug_is_rejected(client: AsyncClient, clean_database: str) -> None:
    response = await client.post(
        "/api/v1/technologies",
        json={"name": "Example", "slug": "Not A Slug"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_INPUT"
