from __future__ import annotations

import logging
import re

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import ManagedBot, User
from app.services.bots_manager import BotsManager

log = logging.getLogger(__name__)


async def get_or_create_user(session: AsyncSession, telegram_id: int) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None:
        user = User(telegram_id=telegram_id)
        session.add(user)
        await session.flush()
        log.info("New engine user telegram_id=%s", telegram_id)
    return user


TOKEN_RE = re.compile(r"\b(\d{5,}:[A-Za-z0-9_-]{10,})\b")


def token_from_message(message: Message) -> str | None:
    # A forwarded BotFather text can include explanatory prose, hence search rather than fullmatch.
    body = message.text or message.caption or ""
    match = TOKEN_RE.search(body)
    return match.group(1) if match else None


async def process_token(message: Message, sessions: async_sessionmaker[AsyncSession], manager: BotsManager) -> bool:
    token = token_from_message(message)
    if not token:
        await message.answer("❌ Invalid token.\nPlease double-check the token or forward the BotFather message again.")
        return False
    temporary = Bot(token, default=DefaultBotProperties(parse_mode="HTML"))
    try:
        identity = await temporary.get_me()
    except Exception:
        await message.answer("❌ Invalid token.\nPlease double-check the token or forward the BotFather message again.")
        return False
    finally:
        await temporary.session.close()
    if not identity.username:
        await message.answer("❌ Invalid token.\nPlease double-check the token or forward the BotFather message again.")
        return False
    async with sessions() as session:
        owner = await get_or_create_user(session, message.from_user.id)
        existing = await session.scalar(select(ManagedBot).where(ManagedBot.bot_token == token))
        if existing and existing.owner_id != owner.id:
            await message.answer("❌ This bot is already connected by another YoriGram user.")
            return False
        if existing:
            existing.status = "active"
            existing.bot_username = identity.username
            existing.bot_name = identity.full_name
            record = existing
        else:
            record = ManagedBot(owner_id=owner.id, bot_token=token, bot_username=identity.username,
                                bot_name=identity.full_name, forward_chat_id=message.from_user.id,
                                language="en", status="active")
            session.add(record)
            await session.flush()
            log.info("New managed bot id=%s owner=%s", record.id, message.from_user.id)
        await session.commit()
        bot_id = record.id
    await manager.start(bot_id, token)
    await message.answer(f"✅ Your bot is live now!\n\nBot: @{identity.username}\n\n"
                         "All new messages sent to this bot will be forwarded to your chosen destination (by default: your DM).\n\n"
                         "You can manage this bot from the <b>Manage</b> menu.",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                             InlineKeyboardButton(text=f"👉 Open @{identity.username}", url=f"https://t.me/{identity.username}")
                         ]]))
    return True
