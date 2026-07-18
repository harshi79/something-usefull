from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.handlers.child_engine import register_child_handlers
from app.models import ManagedBot
from app.services.albums import AlbumBuffer
from app.services.metrics import CHILD_BOTS
from app.services.rate_limit import RateLimiter

log = logging.getLogger(__name__)


@dataclass
class ChildWorker:
    bot: Bot
    dispatcher: Dispatcher
    task: asyncio.Task[None]
    album_buffer: AlbumBuffer
    rate_limiter: RateLimiter


class BotsManager:
    """Owns polling clients for all enabled customer bots in one process."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        rate_limit_per_minute: int = 20,
    ) -> None:
        self.sessions = sessions
        self.rate_limit_per_minute = rate_limit_per_minute
        self._workers: dict[int, ChildWorker] = {}

    async def load_active(self) -> None:
        async with self.sessions() as session:
            bots = (await session.scalars(
                select(ManagedBot).where(ManagedBot.status == "active")
            )).all()
        for managed in bots:
            await self.start(managed.id, managed.bot_token)
        CHILD_BOTS.set(len(self._workers))

    async def start(self, bot_id: int, token: str) -> None:
        if bot_id in self._workers:
            # Re-create on token change — caller should stop() first if rotating.
            await self.stop(bot_id)
        bot = Bot(token, default=DefaultBotProperties(parse_mode="HTML"))
        dispatcher = Dispatcher()
        album_buffer = AlbumBuffer()
        rate_limiter = RateLimiter(per_minute=self.rate_limit_per_minute)
        register_child_handlers(
            dispatcher,
            self.sessions,
            bot_id,
            album_buffer=album_buffer,
            rate_limiter=rate_limiter,
        )
        task = asyncio.create_task(self._poll(bot, dispatcher, bot_id), name=f"child-bot-{bot_id}")
        self._workers[bot_id] = ChildWorker(bot, dispatcher, task, album_buffer, rate_limiter)
        CHILD_BOTS.set(len(self._workers))
        log.info("Started child bot id=%s", bot_id)

    async def _poll(self, bot: Bot, dispatcher: Dispatcher, bot_id: int) -> None:
        try:
            await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Child bot polling failed id=%s", bot_id)
            async with self.sessions() as session:
                await session.execute(
                    update(ManagedBot).where(ManagedBot.id == bot_id).values(status="disabled")
                )
                await session.commit()
        finally:
            self._workers.pop(bot_id, None)
            CHILD_BOTS.set(len(self._workers))

    async def stop(self, bot_id: int) -> None:
        worker = self._workers.pop(bot_id, None)
        if not worker:
            return
        worker.task.cancel()
        try:
            await worker.task
        except asyncio.CancelledError:
            pass
        await worker.album_buffer.close()
        await worker.bot.session.close()
        CHILD_BOTS.set(len(self._workers))
        log.info("Stopped child bot id=%s", bot_id)

    def get_bot(self, bot_id: int) -> Bot | None:
        w = self._workers.get(bot_id)
        return w.bot if w else None

    async def shutdown(self) -> None:
        for bot_id in list(self._workers):
            await self.stop(bot_id)
