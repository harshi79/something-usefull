from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import Settings
from app.models import Base


def make_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
    )


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def init_db(engine: AsyncEngine) -> None:
    """Bootstrap the schema.

    ``create_all`` creates any missing tables. The ``ALTER TABLE ... ADD COLUMN
    IF NOT EXISTS`` statements keep existing databases working without forcing a
    full Alembic migration on first boot — Alembic tracks later versions.
    """
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        alters = [
            "ALTER TABLE bots ADD COLUMN IF NOT EXISTS start_video_url TEXT",
            "ALTER TABLE bots ADD COLUMN IF NOT EXISTS use_topics BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE bots ADD COLUMN IF NOT EXISTS welcome_template TEXT",
            "ALTER TABLE bots ADD COLUMN IF NOT EXISTS delivered_reaction BOOLEAN NOT NULL DEFAULT TRUE",
            "ALTER TABLE message_sessions ADD COLUMN IF NOT EXISTS media_group_id VARCHAR(64)",
            "ALTER TABLE message_sessions ADD COLUMN IF NOT EXISTS thread_id BIGINT",
            "ALTER TABLE broadcast_logs ADD COLUMN IF NOT EXISTS bot_id BIGINT",
        ]
        for stmt in alters:
            await connection.execute(text(stmt))
        await connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_msg_sessions_bot_user "
            "ON message_sessions(bot_id, user_id)"
        ))
