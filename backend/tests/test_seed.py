"""Seed file parsing and idempotent catalog seeding."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.database import build_session_factory
from app.infrastructure.repositories import SqlAlchemyTechnologyRepository
from app.infrastructure.seed import load_seed_technologies, seed_catalog

BACKEND_DIR = Path(__file__).resolve().parents[1]
SEED_PATH = BACKEND_DIR / "seed" / "technologies.json"


def _write_seed(path: Path, entries: list[dict[str, str]]) -> Path:
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def test_bundled_seed_file_is_valid() -> None:
    entries = load_seed_technologies(SEED_PATH)

    assert len(entries) == 7
    assert len({entry.slug for entry in entries}) == 7


def test_duplicate_seed_slugs_are_rejected(tmp_path: Path) -> None:
    seed_path = _write_seed(
        tmp_path / "seed.json",
        [{"slug": "python", "name": "Python"}, {"slug": "python", "name": "Python 2"}],
    )

    with pytest.raises(ValueError):
        load_seed_technologies(seed_path)


def test_invalid_seed_slug_is_rejected(tmp_path: Path) -> None:
    seed_path = _write_seed(tmp_path / "seed.json", [{"slug": "Python Docs", "name": "Python"}])

    with pytest.raises(ValueError):
        load_seed_technologies(seed_path)


@pytest.mark.integration
async def test_seeding_is_idempotent(clean_database: str) -> None:
    engine = create_async_engine(clean_database, poolclass=NullPool)
    session_factory = build_session_factory(engine)
    entries = load_seed_technologies(SEED_PATH)[:3]
    try:
        assert await seed_catalog(session_factory, entries) == 3
        assert await seed_catalog(session_factory, entries) == 0

        async with session_factory() as session:
            technologies = await SqlAlchemyTechnologyRepository(session).list_all()
        assert [technology.slug for technology in technologies] == sorted(
            entry.slug for entry in entries
        )
    finally:
        await engine.dispose()
