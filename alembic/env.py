"""Alembic environment — runs migrations in online-only mode against DATABASE_URL."""
from __future__ import annotations

import logging
import os
from logging.config import fileConfig
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import _convert_database_url_for_psycopg
from app.models import Base

# ── Config ──────────────────────────────────────────────────────────────
config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
logger = logging.getLogger("alembic.env")

target_metadata = Base.metadata


def _sync_url(url: str) -> str:
    """Convert any postgres URL into a *sync* psycopg v3 URL Alembic can run.

    psycopg 3 supports both sync and async; SQLAlchemy's sync engine uses the
    same driver name `postgresql+psycopg`, we just must not pass asyncio-fied
    URL variants (which we don't — the driver is the same).
    """
    converted = _convert_database_url_for_psycopg(url)
    # In case the URL came in as postgresql+asyncpg:// swap scheme.
    p = urlparse(converted)
    if p.scheme.startswith("postgresql+psycopg"):
        return converted
    return urlunparse(
        ("postgresql+psycopg", p.netloc, p.path, p.params, p.query, p.fragment)
    )


def run_migrations_online() -> None:
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        raise RuntimeError("DATABASE_URL env var is required to run alembic migrations")
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = _sync_url(db_url)
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
