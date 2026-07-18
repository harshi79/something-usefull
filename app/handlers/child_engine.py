from __future__ import annotations

import logging

from aiogram import Dispatcher, F
from aiogram.enums import ChatType
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import ManagedBot, MessageSession
from app.services.templates import render_start

log = logging.getLogger(__name__)
BRANDING = "\n\n—\nPowered by @YoriGramBot"
BRAND_KB = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Create your own", url="https://t.me/YoriGramBot")]])


def register_child_handlers(dp: Dispatcher, sessions: async_sessionmaker[AsyncSession], bot_id: int) -> None:
    async def managed() -> ManagedBot | None:
        async with sessions() as session:
            return await session.get(ManagedBot, bot_id)

    @dp.message(F.text.startswith("/start"))
    async def start(message: Message) -> None:
        if message.chat.type != ChatType.PRIVATE or not message.from_user:
            return
        record = await managed()
        if not record or record.status != "active":
            return
        await message.answer(render_start(record.start_template, record.language, message.from_user) + BRANDING,
                             reply_markup=BRAND_KB)

    @dp.message()
    async def relay(message: Message) -> None:
        record = await managed()
        if not record or record.status != "active":
            return
        # Check destination replies first: owner DM is also a private chat.
        if message.chat.id == record.forward_chat_id and message.reply_to_message:
            forwarded_id = message.reply_to_message.message_id
            async with sessions() as session:
                mapped = await session.scalar(select(MessageSession).where(
                    MessageSession.bot_id == bot_id,
                    MessageSession.forwarded_message_id == forwarded_id,
                ).order_by(MessageSession.id.desc()))
            if mapped:
                try:
                    await message.bot.copy_message(mapped.user_id, message.chat.id, message.message_id)
                except Exception:
                    log.exception("Could not deliver reply for child bot id=%s", bot_id)
            return
        # Do not treat an unrelated owner/team message as new feedback.
        if message.chat.id == record.forward_chat_id:
            return
        if message.chat.type != ChatType.PRIVATE:
            await message.answer("I only work in private chats.")
            return
        if not message.from_user or message.from_user.is_bot:
            return
        try:
            forwarded = await message.bot.forward_message(record.forward_chat_id, message.chat.id, message.message_id)
            async with sessions() as session:
                session.add(MessageSession(bot_id=bot_id, user_id=message.from_user.id,
                    original_message_id=message.message_id, forwarded_message_id=forwarded.message_id))
                await session.commit()
            log.info("Relayed message child_bot=%s user=%s", bot_id, message.from_user.id)
        except Exception:
            log.exception("Could not relay message for child bot id=%s", bot_id)
            await message.answer("Sorry, your message could not be delivered right now. Please try again later.")
