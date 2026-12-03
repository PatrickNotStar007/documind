"""Alembic environment: asynchronous SQLAlchemy engine, settings from environment."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.infrastructure import models  # noqa: F401  (registers tables on Base.metadata)
from app.infrastructure.config import get_settings
from app.infrastructure.database import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

settings = get_settings()

# An explicit URL (set by tests or by another caller of Alembic) wins over the
# environment; otherwise application settings remain the single source of truth.
database_url = config.get_main_option("sqlalchemy.url") or settings.database_url
# Values from settings may contain characters that ConfigParser treats specially.
config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
# pgvector column dimensions are read from this attribute by migrations (SPEC 7.2).
config.attributes.setdefault("embedding_dim", settings.embedding_dim)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations without a DB connection (emits SQL)."""
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = create_async_engine(database_url, poolclass=pool.NullPool)

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
