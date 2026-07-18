from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import Settings
from app.models import Base


def make_engine(settings: Settings) -> AsyncEngine:
    # pool_pre_ping avoids stale Neon connections after an idle period.
    return create_async_engine(settings.database_url, pool_pre_ping=True, pool_size=3, max_overflow=2)


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def init_db(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        # Lightweight in-place upgrades for deployments created before a column existed.
        # create_all() only builds missing tables, never alters existing ones.
        await connection.execute(text("ALTER TABLE bots ADD COLUMN IF NOT EXISTS start_video_url TEXT"))
