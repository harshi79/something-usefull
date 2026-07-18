from __future__ import annotations

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.handlers.broadcast import register_broadcast_handlers
from app.handlers.menus import register_menu_handlers
from app.services.bots_manager import BotsManager


def create_engine_dispatcher(settings: Settings, sessions: async_sessionmaker[AsyncSession], manager: BotsManager) -> Dispatcher:
    dispatcher = Dispatcher()
    # Short-lived workflow state; users can always reopen a menu after a restart.
    states: dict[int, tuple[str, int | None]] = {}
    register_broadcast_handlers(dispatcher, sessions, settings.owner_id)
    register_menu_handlers(dispatcher, sessions, manager, states, settings.engine_video_url)
    return dispatcher


async def run_engine_bot(settings: Settings, sessions: async_sessionmaker[AsyncSession], manager: BotsManager) -> None:
    bot = Bot(settings.engine_bot_token, default=DefaultBotProperties(parse_mode="HTML"))
    dispatcher = create_engine_dispatcher(settings, sessions, manager)
    try:
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        await bot.session.close()
