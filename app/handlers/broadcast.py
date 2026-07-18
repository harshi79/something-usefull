from __future__ import annotations

import asyncio
import logging

from aiogram import Dispatcher, F
from aiogram.types import Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import BroadcastLog, ManagedBot, MessageSession, User

log = logging.getLogger(__name__)


def register_broadcast_handlers(dp: Dispatcher, sessions: async_sessionmaker[AsyncSession], owner_id: int) -> None:
    @dp.message(F.text == "/stats")
    async def stats(message: Message) -> None:
        if not message.from_user or message.from_user.id != owner_id:
            return
        async with sessions() as session:
            bots = await session.scalar(select(func.count()).select_from(ManagedBot).where(ManagedBot.status == "active"))
            owners = await session.scalar(select(func.count()).select_from(User))
            relayed = await session.scalar(select(func.count()).select_from(MessageSession))
        await message.answer(f"📊 <b>yorigram stats</b>\n🤖 active bots: {bots}\n👑 owners: {owners}\n📨 messages relayed: {relayed}")

    @dp.message(F.text == "/bcast")
    async def broadcast(message: Message) -> None:
        if not message.from_user or message.from_user.id != owner_id:
            return
        if not message.reply_to_message:
            await message.answer("reply to any message with /bcast and i'll ship it to everyone 📢")
            return
        async with sessions() as session:
            targets = list((await session.scalars(select(User.telegram_id))).all())
        success = failed = 0
        for target in targets:
            try:
                await message.bot.copy_message(target, message.chat.id, message.reply_to_message.message_id)
                success += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.04)  # gentle below Telegram's global rate limit
        async with sessions() as session:
            session.add(BroadcastLog(total_targets=len(targets), success=success, failed=failed))
            await session.commit()
        log.info("Broadcast done total=%s success=%s failed=%s", len(targets), success, failed)
        await message.answer(f"📢 <b>broadcast delivered</b>\n✅ reached: {success}\n🚫 blocked / failed: {failed}")
