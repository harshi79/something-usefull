from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import ManagedBot
from app.handlers.child_engine import register_child_handlers

log = logging.getLogger(__name__)


@dataclass
class ChildWorker:
    bot: Bot
    dispatcher: Dispatcher
    task: asyncio.Task[None]


class BotsManager:
    """Owns polling clients for all enabled customer bots in this one process."""
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions
        self._workers: dict[int, ChildWorker] = {}

    async def load_active(self) -> None:
        async with self.sessions() as session:
            bots = (await session.scalars(select(ManagedBot).where(ManagedBot.status == "active"))).all()
        for managed in bots:
            await self.start(managed.id, managed.bot_token)

    async def start(self, bot_id: int, token: str) -> None:
        if bot_id in self._workers:
            return
        bot = Bot(token, default=DefaultBotProperties(parse_mode="HTML"))
        dispatcher = Dispatcher()
        register_child_handlers(dispatcher, self.sessions, bot_id)
        task = asyncio.create_task(self._poll(bot, dispatcher, bot_id), name=f"child-bot-{bot_id}")
        self._workers[bot_id] = ChildWorker(bot, dispatcher, task)
        log.info("Started child bot id=%s", bot_id)

    async def _poll(self, bot: Bot, dispatcher: Dispatcher, bot_id: int) -> None:
        try:
            await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Child bot polling failed id=%s", bot_id)
            # Do not continually retry a revoked/invalid token on Render.
            async with self.sessions() as session:
                await session.execute(update(ManagedBot).where(ManagedBot.id == bot_id).values(status="disabled"))
                await session.commit()

    async def stop(self, bot_id: int) -> None:
        worker = self._workers.pop(bot_id, None)
        if not worker:
            return
        # Cancelling is safe even if this worker has not reached start_polling yet.
        worker.task.cancel()
        try:
            await worker.task
        except asyncio.CancelledError:
            pass
        # Close the bot session once — _poll no longer closes it to avoid double-close.
        await worker.bot.session.close()
        log.info("Stopped child bot id=%s", bot_id)

    async def shutdown(self) -> None:
        for bot_id in list(self._workers):
            await self.stop(bot_id)
