from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import ManagedBot, User
from app.services.bots_manager import BotsManager
from app.services.destinations import forwarded_chat
from app.handlers.connect import process_token

log = logging.getLogger(__name__)
WELCOME = ("Welcome to <b>YoriGram</b> – a feedback bot engine for Telegram.\n"
           "Connect your own bot and get all messages delivered to your private inbox, group, or channel.")
HELP = ("How YoriGram works:\n"
        "1. Create a new bot with <b>@BotFather</b>.\n\n"
        "2. Connect it here by sending its token.\n"
        "3. We turn your bot into a Livegram-style feedback bot – all messages go to your private DM, group, or channel.\n"
        "4. You reply from there, and your users get your answers directly.")
CONSENT = """Before you continue, please read this carefully:

By pressing <b>Accept</b>, you confirm that:
- You are knowingly sharing your bot token with <b>YoriGram</b>.
- You understand that anyone who has this token can fully control your bot (send messages, ban users, etc.).
- You trust YoriGram to use your token <b>only</b> to run a feedback bot for you, not for spam or anything illegal.
- You can disconnect your bot at any time and regenerate the token via @BotFather.

If you do not agree with this, do <b>not</b> use this service."""
TOKEN_TEXT = """To connect a bot, follow these two steps:

1️⃣ Open <b>@BotFather</b> and create a new bot.
2️⃣ You will get a token (for example: <code>12345:6789ABCDEF</code>). Just forward that message here or copy–paste the token into this chat.

⚠️ <b>Warning:</b>
Do <b>not</b> connect bots that are already used by other services like Chatfuel, Manybot, etc.
Connecting the same bot to multiple platforms may break it or cause spam."""


def kb(*rows: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=text, url=data) if data.startswith("http") else InlineKeyboardButton(text=text, callback_data=data)
        for text, data in row] for row in rows])

HOME_KB = kb([("Help", "menu:help"), ("Connect", "menu:connect")], [("Manage", "menu:manage")])
BACK_HOME = kb([("⬅️ Back", "menu:back_home")])


async def _edit(query: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    await query.answer()
    if not query.message:
        return
    try:
        await query.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


async def get_or_create_user(session: AsyncSession, telegram_id: int) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None:
        user = User(telegram_id=telegram_id)
        session.add(user)
        await session.flush()
        log.info("New engine user telegram_id=%s", telegram_id)
    return user


def register_menu_handlers(dp: Dispatcher, sessions: async_sessionmaker[AsyncSession], manager: BotsManager,
                           states: dict[int, tuple[str, int | None]]) -> None:
    @dp.message(F.text.startswith("/start"))
    async def start(message: Message) -> None:
        if message.from_user:
            states.pop(message.from_user.id, None)
        await message.answer(WELCOME, reply_markup=HOME_KB)

    @dp.callback_query(F.data.startswith("menu:"))
    async def menu(query: CallbackQuery) -> None:
        if not query.from_user or not query.data:
            return
        action = query.data.split(":", 1)[1]
        if action == "help":
            await _edit(query, HELP, BACK_HOME)
        elif action == "back_home":
            states.pop(query.from_user.id, None)
            await _edit(query, WELCOME, HOME_KB)
        elif action == "connect":
            async with sessions() as session:
                user = await get_or_create_user(session, query.from_user.id)
                accepted = user.consent_given
                await session.commit()
            if accepted:
                states[query.from_user.id] = ("connect", None)
                await _edit(query, TOKEN_TEXT, BACK_HOME)
            else:
                await _edit(query, CONSENT, kb([("✅ Accept", "connect:accept")], [("⬅️ Back", "menu:back_home")]))
        elif action == "manage":
            await show_manage(query, sessions)

    @dp.callback_query(F.data == "connect:accept")
    async def accept(query: CallbackQuery) -> None:
        if not query.from_user:
            return
        async with sessions() as session:
            user = await get_or_create_user(session, query.from_user.id)
            user.consent_given = True
            await session.commit()
        states[query.from_user.id] = ("connect", None)
        await _edit(query, TOKEN_TEXT, BACK_HOME)

    @dp.callback_query(F.data.startswith("bot:"))
    async def bot_actions(query: CallbackQuery) -> None:
        if not query.from_user or not query.data:
            return
        parts = query.data.split(":")
        action = parts[1]
        try:
            bot_id = int(parts[2])
        except (IndexError, ValueError):
            await query.answer("Invalid bot", show_alert=True); return
        async with sessions() as session:
            owner = await session.scalar(select(User).where(User.telegram_id == query.from_user.id))
            record = await session.get(ManagedBot, bot_id)
            if not owner or not record or record.owner_id != owner.id:
                await query.answer("This bot is not yours.", show_alert=True); return
            if action == "settings":
                await _edit(query, f"Here it is: @{record.bot_username}\nWhat do you want to do with this bot?", settings_kb(bot_id))
            elif action == "set_dest":
                states[query.from_user.id] = ("destination", bot_id)
                text = (f"Destination settings for @{record.bot_username}\n\nBy default, all messages go to your DM. "
                        "You can change it to a private group or channel for your team.\n\nTo connect a destination:  \n"
                        "1️⃣ Add your bot to the group/channel as an admin.  \n"
                        "2️⃣ Forward <b>any</b> message from that group/channel to this chat.  \nWe will detect the chat automatically.")
                await _edit(query, text, kb([("Use my DM", f"bot:set_dest_dm:{bot_id}")], [("⬅️ Back", f"bot:settings:{bot_id}")]))
            elif action == "set_dest_dm":
                record.forward_chat_id = query.from_user.id
                await session.commit()
                states.pop(query.from_user.id, None)
                await _edit(query, "✅ Destination updated.\nAll messages will now go to your DM.", settings_kb(bot_id))
            elif action == "lang":
                await _edit(query, "Select the language for your bot messages (we apply this to your bot’s auto texts, not your personal language).",
                            kb([("English", f"bot:lang_set:{bot_id}:en")], [("Hindi", f"bot:lang_set:{bot_id}:hi")], [("⬅️ Back", f"bot:settings:{bot_id}")]))
            elif action == "lang_set" and len(parts) == 4 and parts[3] in {"en", "hi"}:
                record.language = parts[3]
                await session.commit()
                await _edit(query, "✅ Language updated.", settings_kb(bot_id))
            elif action == "set_start":
                states[query.from_user.id] = ("start_template", bot_id)
                text = ("Let's set your bot's <b>/start</b> message.\n\nYou can use the following variables:\n\n"
                        "- <code>{mention}</code> – user mention\n- <code>{id}</code> – user ID\n- <code>{username}</code> – @username (if available)\n"
                        "- <code>{first_name}</code> – user's first name\n\nExample:<code>Hi {first_name}! 👋</code>\n"
                        "<code>This bot sends your message directly to me.\nType anything and I’ll reply as soon as I can.</code>")
                await _edit(query, text, kb([("⬅️ Back", f"bot:settings:{bot_id}")]))
            elif action == "disconnect":
                record.status = "disabled"
                await session.commit()
                await manager.stop(bot_id)
                states.pop(query.from_user.id, None)
                await _edit(query, "This bot has been disconnected.\nYou can reconnect it later by sending its token again.\nWe recommend regenerating its token via @BotFather.", BACK_HOME)

    @dp.message()
    async def input_handler(message: Message) -> None:
        if not message.from_user:
            return
        state = states.get(message.from_user.id)
        if not state:
            return
        kind, bot_id = state
        if kind == "connect":
            if await process_token(message, sessions, manager):
                states.pop(message.from_user.id, None)
            return
        if kind == "destination":
            source = forwarded_chat(message)
            if not source:
                await message.answer("Please forward a message from the group or channel you want to use."); return
            chat_id, title = source
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if owner and record and record.owner_id == owner.id:
                    record.forward_chat_id = chat_id
                    await session.commit()
                    states.pop(message.from_user.id, None)
                    await message.answer(f"✅ Destination updated.\nAll messages will now go to: {title}.")
            return
        if kind == "start_template":
            if not message.text:
                await message.answer("Please send the /start template as text."); return
            async with sessions() as session:
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if record:
                    record.start_template = message.text
                    await session.commit()
                    states.pop(message.from_user.id, None)
                    await message.answer("✅ Your /start message has been saved.")
            return


def settings_kb(bot_id: int) -> InlineKeyboardMarkup:
    return kb([("Set group/channel", f"bot:set_dest:{bot_id}")], [("Language", f"bot:lang:{bot_id}")],
              [("Set /start message", f"bot:set_start:{bot_id}")], [("Disconnect", f"bot:disconnect:{bot_id}")],
              [("⬅️ Back to bot list", "menu:manage")])


async def show_manage(query: CallbackQuery, sessions: async_sessionmaker[AsyncSession]) -> None:
    if not query.from_user:
        return
    async with sessions() as session:
        owner = await session.scalar(select(User).where(User.telegram_id == query.from_user.id))
        records = [] if not owner else (await session.scalars(select(ManagedBot).where(ManagedBot.owner_id == owner.id))).all()
    if not records:
        await _edit(query, "You haven't connected any bots yet.\nUse <b>Connect</b> to add your first bot.",
                    kb([("Connect a new bot", "menu:connect")], [("⬅️ Back", "menu:back_home")]))
    else:
        rows = [[(f"@{record.bot_username}", f"bot:settings:{record.id}")] for record in records]
        rows.append([("⬅️ Back", "menu:back_home")])
        await _edit(query, "Your connected bots:", kb(*rows))
