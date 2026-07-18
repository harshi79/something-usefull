from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import BaseStorage
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.handlers.broadcast import register_broadcast_handlers
from app.handlers.menus import register_menu_handlers
from app.services.bots_manager import BotsManager

log = logging.getLogger(__name__)


def _build_storage(settings: Settings) -> BaseStorage:
    if settings.redis_url:
        try:
            from aiogram.fsm.storage.redis import RedisStorage  # noqa: WPS433
            storage = RedisStorage.from_url(settings.redis_url)
            log.info("Using Redis FSM storage at %s", settings.redis_url)
            return storage
        except Exception:
            log.exception("Could not connect to Redis at %s — falling back to in-memory storage",
                          settings.redis_url)
    return MemoryStorage()


def create_engine_dispatcher(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    manager: BotsManager,
) -> Dispatcher:
    storage = _build_storage(settings)
    dispatcher = Dispatcher(storage=storage)
    states: dict[int, tuple[str, int | None]] = {}
    register_broadcast_handlers(dispatcher, sessions, settings.owner_id, settings.broadcast_sleep)
    register_menu_handlers(dispatcher, sessions, manager, states, settings.engine_video_url,
                           owner_id=settings.owner_id)
    return dispatcher


async def run_engine_bot(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    manager: BotsManager,
) -> None:
    bot = Bot(settings.engine_bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    dispatcher = create_engine_dispatcher(settings, sessions, manager)
    try:
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        await bot.session.close()
