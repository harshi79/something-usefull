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


INVALID_TOKEN = ("❌ that's not a valid token bestie.\n"
                 "double-check it, or forward the @BotFather message again 🙏")


async def process_token(message: Message, sessions: async_sessionmaker[AsyncSession], manager: BotsManager) -> bool:
    token = token_from_message(message)
    if not token:
        await message.answer(INVALID_TOKEN)
        return False
    temporary = Bot(token, default=DefaultBotProperties(parse_mode="HTML"))
    try:
        identity = await temporary.get_me()
    except Exception:
        await message.answer(INVALID_TOKEN)
        return False
    finally:
        await temporary.session.close()
    if not identity.username:
        await message.answer(INVALID_TOKEN)
        return False
    async with sessions() as session:
        owner = await get_or_create_user(session, message.from_user.id)
        # One live bot per username: refuse to connect a bot that's already
        # running under a different account (avoids two engines polling one bot).
        dup = await session.scalar(
            select(ManagedBot).where(
                ManagedBot.bot_username == identity.username, ManagedBot.status == "active"
            )
        )
        if dup and dup.owner_id != owner.id:
            await message.answer(
                f"❌ a bot with username @{identity.username} is already connected to another account.\n"
                "one bot per username — disconnect it there first, or use a different bot 🔑"
            )
            return False
        existing = await session.scalar(select(ManagedBot).where(ManagedBot.bot_token == token))
        if existing and existing.owner_id != owner.id:
            await message.answer("❌ someone else already connected this bot.\n"
                                 "if it's actually yours, grab a fresh token from @BotFather and try again 🔑")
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
    await message.answer(f"she's live!! 🚀\n\nbot: @{identity.username}\n\n"
                         "every message your bot gets now lands in your dms (change the destination anytime "
                         "from the settings).\n\n"
                         "go test it — send your bot a message and watch the magic ✨\n"
                         "manage everything from <b>my bots</b> ⚙️",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                             InlineKeyboardButton(text=f"🚀 open @{identity.username}", url=f"https://t.me/{identity.username}")
                         ]]))
    return True
