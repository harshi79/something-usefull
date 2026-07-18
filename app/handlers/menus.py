from __future__ import annotations

import html
import logging

from aiogram import Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import ManagedBot, User
from app.services.bots_manager import BotsManager
from app.services.destinations import forwarded_chat
from app.services.video import VideoUrlError, normalize_video_url, probe_video_url
from app.handlers.connect import process_token

log = logging.getLogger(__name__)

WELCOME = ("yo {name} 👋 welcome to <b>YoriGram</b>\n\n"
           "the feedback-bot factory ⚡ plug in any bot you own and every message your customers send "
           "lands straight in your dms, your squad's group, or your channel. you reply from there, "
           "they get it back instantly.\n\n"
           "no code. no stress. all vibes ✨")
HELP = ("how yorigram actually works ⚙️\n\n"
        "1️⃣ make a fresh bot with <b>@BotFather</b> — takes 30 seconds, fr\n"
        "2️⃣ hit <b>connect a bot</b> and drop the token here\n"
        "3️⃣ your bot becomes a livegram-style feedback machine 📥 every message goes straight to your dm, group or channel\n"
        "4️⃣ you reply from there → your user gets it instantly ⚡\n\n"
        "you're basically running a support empire from one chat. big moves only 🚀")
CONSENT = ("hold up — real talk for a sec 🛑\n\n"
           "by tapping <b>i accept</b> you confirm that:\n"
           "• you're knowingly sharing your bot token with <b>YoriGram</b>\n"
           "• you get that this token = full control of that bot (send messages, ban users, all of it)\n"
           "• yorigram uses your token <b>only</b> to run your feedback bot — never spam, never shady stuff\n"
           "• you can disconnect anytime and regenerate the token in @BotFather, easy\n\n"
           "not cool with this? no hard feelings — just don't use the service ✌️")
TOKEN_TEXT = ("let's plug in your bot 🔌\n\n"
              "1️⃣ open <b>@BotFather</b> and create a new bot\n"
              "2️⃣ copy the token it gives you (looks like <code>12345:6789ABCDEF</code>) — paste it here, "
              "or just forward botfather's message\n\n"
              "⚠️ <b>quick warning:</b>\n"
              "don't connect bots already hooked up to other builders (chatfuel, manybot, etc). "
              "one bot, one home — otherwise stuff breaks and nobody wants that 😭")
SET_DEST_TEXT = ("📍 destination for @{username}\n\n"
                 "right now every message drops into your dms. wanna route them to a squad group "
                 "or a channel instead? easy:\n\n"
                 "1️⃣ add your bot to that group/channel as an <b>admin</b>\n"
                 "2️⃣ forward <b>any</b> message from it back here\n\n"
                 "we'll sniff out the chat automatically 🕵️")
LANG_TEXT = ("🌐 pick your bot's language\n\n"
             "this changes your bot's auto replies — not yours, you multilingual icon ✨")
SET_START_TEXT = ("✉️ craft your bot's /start vibe\n\n"
                  "drop the first message your customers ever see. you can use:\n\n"
                  "• <code>{mention}</code> — tags the user\n"
                  "• <code>{id}</code> — their user id\n"
                  "• <code>{username}</code> — their @ (if they have one)\n"
                  "• <code>{first_name}</code> — their first name\n\n"
                  "example:\n<code>yo {first_name} 👋 drop your message and the team will get back to you ⚡</code>")
SET_VIDEO_TEXT = ("🎬 give your /start a main-character moment\n\n"
                  "paste a <b>direct video link</b> and it'll play every time someone hits start "
                  "on your bot 🔥\n\n"
                  "<b>the rules:</b>\n"
                  "• paste a <b>url</b> — don't send the video file itself\n"
                  "• the link must point straight at the file (ends in .mp4, .mov, .webm…)\n"
                  "• keep it under <b>20 mb</b> — telegram's house rules\n\n"
                  "<b>free hosts that slap:</b>\n"
                  "🐱 catbox.moe → https://catbox.moe — upload, copy the files.catbox.moe link\n"
                  "📦 dropbox → https://www.dropbox.com — share → copy link, we auto-fix it for you\n\n"
                  "paste the link below 👇")
SETTINGS_TEXT = "⚙️ <b>@{username}</b> — control room\nwhat are we changing today?"


def kb(*rows: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=text, url=data) if data.startswith("http") else InlineKeyboardButton(text=text, callback_data=data)
        for text, data in row] for row in rows])


HOME_KB = kb([("✨ how it works", "menu:help"), ("🔌 connect a bot", "menu:connect")], [("🤖 my bots", "menu:manage")])
BACK_HOME = kb([("🔙 back to home", "menu:back_home")])


def _home_text(first_name: str | None) -> str:
    return WELCOME.format(name=html.escape(first_name or "legend"))


async def _edit(query: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    """Edit whichever surface we're on — the home video carries captions, not text."""
    await query.answer()
    message = query.message
    if not message:
        return
    try:
        if message.text is None:
            await message.edit_caption(caption=text, reply_markup=markup)
        else:
            await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


async def _send_home_video(message: Message, caption: str, video_url: str, cache: dict[str, str]) -> None:
    """Send the branded video home, caching Telegram's file_id after the first upload.

    Falls back to a plain text home if the link hiccups so /start never feels broken.
    """
    if video_url:
        try:
            sent = await message.answer_video(video=cache.get(video_url, video_url), caption=caption, reply_markup=HOME_KB)
            if sent.video and video_url not in cache:
                cache[video_url] = sent.video.file_id
                log.info("Engine branding video cached as file_id for url=%s", video_url)
            return
        except Exception:
            log.exception("Could not send engine branding video; falling back to text")
    await message.answer(caption, reply_markup=HOME_KB)


async def _show_home(query: CallbackQuery, video_url: str, cache: dict[str, str]) -> None:
    """Back-to-home keeps the video pinned: re-caption the media message when we can."""
    await query.answer()
    message = query.message
    if not message:
        return
    text = _home_text(query.from_user.first_name if query.from_user else None)
    if message.text is None or not video_url:
        try:
            if message.text is None:
                await message.edit_caption(caption=text, reply_markup=HOME_KB)
            else:
                await message.edit_text(text, reply_markup=HOME_KB)
            return
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return
    # The home message lost its media (or never had it) — replace it with the video.
    try:
        await message.delete()
    except TelegramBadRequest:
        pass
    await _send_home_video(message, text, video_url, cache)


async def get_or_create_user(session: AsyncSession, telegram_id: int) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None:
        user = User(telegram_id=telegram_id)
        session.add(user)
        await session.flush()
        log.info("New engine user telegram_id=%s", telegram_id)
    return user


def register_menu_handlers(dp: Dispatcher, sessions: async_sessionmaker[AsyncSession], manager: BotsManager,
                           states: dict[int, tuple[str, int | None]], engine_video_url: str = "") -> None:
    # file_id cache for the engine bot's own branding video (per-bot token).
    video_cache: dict[str, str] = {}

    @dp.message(F.text.startswith("/start"))
    async def start(message: Message) -> None:
        if message.from_user:
            states.pop(message.from_user.id, None)
        await _send_home_video(message, _home_text(message.from_user.first_name if message.from_user else None),
                               engine_video_url, video_cache)

    @dp.callback_query(F.data.startswith("menu:"))
    async def menu(query: CallbackQuery) -> None:
        if not query.from_user or not query.data:
            return
        action = query.data.split(":", 1)[1]
        if action == "help":
            await _edit(query, HELP, BACK_HOME)
        elif action == "back_home":
            states.pop(query.from_user.id, None)
            await _show_home(query, engine_video_url, video_cache)
        elif action == "connect":
            async with sessions() as session:
                user = await get_or_create_user(session, query.from_user.id)
                accepted = user.consent_given
                await session.commit()
            if accepted:
                states[query.from_user.id] = ("connect", None)
                await _edit(query, TOKEN_TEXT, BACK_HOME)
            else:
                await _edit(query, CONSENT, kb([("✅ i accept", "connect:accept")], [("🔙 back", "menu:back_home")]))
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
            await query.answer("invalid bot", show_alert=True); return
        async with sessions() as session:
            owner = await session.scalar(select(User).where(User.telegram_id == query.from_user.id))
            record = await session.get(ManagedBot, bot_id)
            if not owner or not record or record.owner_id != owner.id:
                await query.answer("that's not your bot bestie 🚫", show_alert=True); return
            if action == "settings":
                await _edit(query, SETTINGS_TEXT.format(username=record.bot_username), settings_kb(bot_id))
            elif action == "set_dest":
                states[query.from_user.id] = ("destination", bot_id)
                await _edit(query, SET_DEST_TEXT.format(username=record.bot_username),
                            kb([("💬 keep it in my dms", f"bot:set_dest_dm:{bot_id}")], [("🔙 back", f"bot:settings:{bot_id}")]))
            elif action == "set_dest_dm":
                record.forward_chat_id = query.from_user.id
                await session.commit()
                states.pop(query.from_user.id, None)
                await _edit(query, "✅ locked in — every message now lands in your dms 📥", settings_kb(bot_id))
            elif action == "lang":
                await _edit(query, LANG_TEXT,
                            kb([("🇬🇧 english", f"bot:lang_set:{bot_id}:en")], [("🇮🇳 hindi", f"bot:lang_set:{bot_id}:hi")],
                               [("🔙 back", f"bot:settings:{bot_id}")]))
            elif action == "lang_set" and len(parts) == 4 and parts[3] in {"en", "hi"}:
                record.language = parts[3]
                await session.commit()
                await _edit(query, "✅ language updated — your bot speaks it now 🗣️", settings_kb(bot_id))
            elif action == "set_start":
                states[query.from_user.id] = ("start_template", bot_id)
                await _edit(query, SET_START_TEXT, kb([("🔙 back", f"bot:settings:{bot_id}")]))
            elif action == "set_video":
                states[query.from_user.id] = ("start_video", bot_id)
                rows: list[list[tuple[str, str]]] = []
                if record.start_video_url:
                    rows.append([("🗑 remove current video", f"bot:video_clear:{bot_id}")])
                rows.append([("🔙 back", f"bot:settings:{bot_id}")])
                await _edit(query, SET_VIDEO_TEXT, kb(*rows))
            elif action == "video_clear":
                record.start_video_url = None
                await session.commit()
                states.pop(query.from_user.id, None)
                await _edit(query, "🗑 video removed — /start is back to text-only. clean slate ✨", settings_kb(bot_id))
            elif action == "disconnect":
                record.status = "disabled"
                await session.commit()
                await manager.stop(bot_id)
                states.pop(query.from_user.id, None)
                await _edit(query, "your bot's disconnected 🥲\nreconnect anytime by sending the token again — "
                                   "but regenerate it in @BotFather first, stay safe 🔐", BACK_HOME)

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
                await message.answer("nah, i need a <b>forwarded message</b> from the group/channel you want — "
                                     "that's how i find it 🔁")
                return
            chat_id, title = source
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if owner and record and record.owner_id == owner.id:
                    record.forward_chat_id = chat_id
                    await session.commit()
                    states.pop(message.from_user.id, None)
                    await message.answer(f"✅ locked in — messages now land in: {title} 📥")
            return
        if kind == "start_template":
            if not message.text:
                await message.answer("words only for this one — send the /start template as text ✍️")
                return
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if owner and record and record.owner_id == owner.id:
                    record.start_template = message.text
                    await session.commit()
                    states.pop(message.from_user.id, None)
                    await message.answer("✅ your new start message is saved — go check the drip on your bot 💅")
            return
        if kind == "start_video":
            if not message.text:
                await message.answer("❌ bestie, that's a file — i need the <b>link</b>, not the video.\n"
                                     "upload it at https://catbox.moe (or dropbox) and paste the url here 🔗")
                return
            try:
                url = normalize_video_url(message.text)
            except VideoUrlError as exc:
                if exc.args and exc.args[0] == "not_direct":
                    await message.answer("❌ that link isn't a <b>direct</b> video link — it should end in "
                                         ".mp4 / .mov / .webm (catbox & dropbox links are good to go).\n\n"
                                         "fastest fix: upload at https://catbox.moe and paste the "
                                         "files.catbox.moe link 🐱")
                else:
                    await message.answer("❌ that doesn't look like a link — paste the video url, "
                                         "it starts with https:// 🔗")
                return
            reason = await probe_video_url(url)
            if reason:
                if reason == "too_big":
                    await message.answer("❌ that video's over <b>20 mb</b> — telegram won't fetch it. "
                                         "shrink it and try again 🙏")
                elif reason == "not_video":
                    await message.answer("❌ that link serves a webpage, not a video — i need the "
                                         "<b>direct</b> file link. catbox.moe never misses 🐱")
                else:
                    await message.answer("❌ couldn't reach that link — double-check the url and try again 🔗")
                return
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if not owner or not record or record.owner_id != owner.id:
                    states.pop(message.from_user.id, None)
                    return
                record.start_video_url = url
                await session.commit()
                states.pop(message.from_user.id, None)
                await message.answer(f"✅ start video locked in 🎬\nhit /start on @{record.bot_username} "
                                     "and watch the premiere ✨",
                                     reply_markup=kb([("⚙️ back to settings", f"bot:settings:{record.id}")]))
            return


def settings_kb(bot_id: int) -> InlineKeyboardMarkup:
    return kb([("📍 set group / channel", f"bot:set_dest:{bot_id}")], [("🌐 language", f"bot:lang:{bot_id}")],
              [("✉️ edit /start message", f"bot:set_start:{bot_id}")], [("🎬 start video", f"bot:set_video:{bot_id}")],
              [("💀 disconnect", f"bot:disconnect:{bot_id}")], [("🔙 back to my bots", "menu:manage")])


async def show_manage(query: CallbackQuery, sessions: async_sessionmaker[AsyncSession]) -> None:
    if not query.from_user:
        return
    async with sessions() as session:
        owner = await session.scalar(select(User).where(User.telegram_id == query.from_user.id))
        records = [] if not owner else (await session.scalars(select(ManagedBot).where(ManagedBot.owner_id == owner.id))).all()
    if not records:
        await _edit(query, "no bots connected yet 😴\nhit <b>connect</b> and let's launch your first one — "
                           "takes like a minute ⏱️",
                    kb([("🔌 connect your first bot", "menu:connect")], [("🔙 back to home", "menu:back_home")]))
    else:
        rows = [[(f"@{record.bot_username}", f"bot:settings:{record.id}")] for record in records]
        rows.append([("🔙 back to home", "menu:back_home")])
        await _edit(query, "🤖 your bot squad — tap one to run its settings:", kb(*rows))
