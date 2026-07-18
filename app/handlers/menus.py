from __future__ import annotations

import html
import logging

from aiogram import Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.handlers.connect import process_token
from app.models import (
    BlockedUser,
    BotAdmin,
    BotStat,
    CannedReply,
    ManagedBot,
    MessageSession,
    User,
)
from app.services.bots_manager import BotsManager
from app.services.destinations import forwarded_chat
from app.services.templates import WELCOME_DISABLED
from app.services.video import VideoUrlError, normalize_video_url, probe_video_url

log = logging.getLogger(__name__)

WELCOME = (
    "yo {name} 👋 welcome to <b>YoriGram v2</b>\n\n"
    "the feedback-bot factory ⚡ plug in any bot you own and every message your customers send "
    "lands straight in your dms, group, channel, or a dedicated forum topic per customer. you reply "
    "from there, they get it back instantly.\n\n"
    "albums forward together ✅ edits sync ✅ canned replies + team admins ✅ no cap 🚀"
)
HELP = (
    "how yorigram actually works ⚙️\n\n"
    "1️⃣ make a fresh bot with <b>@BotFather</b>\n"
    "2️⃣ hit <b>connect a bot</b> and drop the token here\n"
    "3️⃣ your bot becomes a feedback machine 📥 messages → your dm / group / channel / forum topics\n"
    "4️⃣ reply from there → your user gets it instantly ⚡\n\n"
    "owner/team commands in the destination chat:\n"
    "• /block — block the customer you're replying to\n"
    "• /unblock — unblock them\n"
    "• /info — see their id + message count\n"
    "• /r &lt;slug&gt; — fire a canned reply\n\n"
    "big moves only 🚀"
)
CONSENT = (
    "hold up — real talk for a sec 🛑\n\n"
    "by tapping <b>i accept</b> you confirm that:\n"
    "• you're knowingly sharing your bot token with <b>YoriGram</b>\n"
    "• you get that this token = full control of that bot\n"
    "• yorigram uses your token <b>only</b> to run your feedback bot\n"
    "• you can disconnect anytime and regenerate the token in @BotFather\n\n"
    "not cool with this? no hard feelings ✌️"
)
TOKEN_TEXT = (
    "let's plug in your bot 🔌\n\n"
    "1️⃣ open <b>@BotFather</b> and create a new bot\n"
    "2️⃣ copy the token it gives you (looks like <code>12345:6789ABCDEF</code>) — paste it here, "
    "or just forward botfather's message\n\n"
    "⚠️ don't connect bots already hooked up to other builders — one bot, one home 😭"
)
SET_DEST_TEXT = (
    "📍 destination for @{username}\n\n"
    "where should messages land?\n"
    "• keep it in your dms, or\n"
    "• add your bot to a group/channel as <b>admin</b> and forward any message from it back here\n"
    "• if it's a forum supergroup, you can also turn on <b>one topic per customer</b> below 👇"
)
LANG_TEXT = "🌐 pick your bot's language — this changes the auto-replies your customers see."
SET_START_TEXT = (
    "✉️ craft your bot's /start vibe\n\n"
    "variables you can use:\n"
    "• <code>{mention}</code> — tags the user\n"
    "• <code>{id}</code> — their user id\n"
    "• <code>{username}</code> — their @\n"
    "• <code>{first_name}</code> — their first name\n\n"
    "send <b>-</b> to reset to default."
)
SET_WELCOME_TEXT = (
    "👋 after-message welcome\n\n"
    "sent once right after the customer's first message, so they know you got it.\n"
    "variables are the same as /start (<code>{first_name}</code>, <code>{mention}</code>, etc.).\n\n"
    "send <b>-</b> for default, or <b>off</b> to disable this message entirely."
)
SET_VIDEO_TEXT = (
    "🎬 give your /start a main-character moment\n\n"
    "paste a <b>direct imglink.cc url</b> (ends in .mp4, ≤ 20 mb).\n"
    "upload at https://imglink.cc then paste the cdn link."
)
SETTINGS_TEXT = "⚙️ <b>@{username}</b> — control room"
ADD_ADMIN_TEXT = (
    "👥 add a team admin\n\n"
    "forward ANY message from the teammate (they must have messaged this bot at least once "
    "to be linkable, or just forward any of their messages anywhere). admins can reply to "
    "customers from the destination chat, but can't change bot settings."
)
ADD_CANNED_TEXT = (
    "💬 add a canned reply\n\n"
    "send it as <code>slug | reply text</code> — for example:\n"
    "<code>hours | we're open 9am–10pm IST every day ⚡</code>\n\n"
    "then type <code>/r hours</code> when replying to a customer to fire it instantly."
)


def kb(*rows: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=text, url=data) if data.startswith("http") else InlineKeyboardButton(text=text, callback_data=data)
        for text, data in row] for row in rows])


BACK_HOME = kb([("🔙 back to home", "menu:back_home")])


def _home_text(first_name: str | None) -> str:
    return WELCOME.format(name=html.escape(first_name or "legend"))


async def _edit(query: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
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


async def get_or_create_user(session: AsyncSession, telegram_id: int) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None:
        user = User(telegram_id=telegram_id)
        session.add(user)
        await session.flush()
        log.info("New engine user telegram_id=%s", telegram_id)
    return user


def register_menu_handlers(
    dp: Dispatcher,
    sessions: async_sessionmaker[AsyncSession],
    manager: BotsManager,
    states: dict[int, tuple[str, int | None]],
    engine_video_url: str = "",
    owner_id: int | None = None,
) -> None:
    video_cache: dict[str, str] = {}

    def home_kb(telegram_id: int | None) -> InlineKeyboardMarkup:
        rows = [
            [("✨ how it works", "menu:help"), ("🔌 connect a bot", "menu:connect")],
            [("🤖 my bots", "menu:manage")],
        ]
        if owner_id is not None and telegram_id == owner_id:
            rows.append([("👑 owner panel", "owner:stats")])
        return kb(*rows)

    async def _send_home_video_to(message: Message, caption: str) -> None:
        markup = home_kb(message.from_user.id if message.from_user else None)
        if engine_video_url:
            try:
                sent = await message.answer_video(
                    video=video_cache.get(engine_video_url, engine_video_url),
                    caption=caption, reply_markup=markup,
                )
                if sent.video and engine_video_url not in video_cache:
                    video_cache[engine_video_url] = sent.video.file_id
                return
            except Exception:
                log.exception("Could not send engine branding video; falling back to text")
        await message.answer(caption, reply_markup=markup)

    async def _show_home(query: CallbackQuery) -> None:
        await query.answer()
        message = query.message
        if not message:
            return
        user_id = query.from_user.id if query.from_user else None
        text = _home_text(query.from_user.first_name if query.from_user else None)
        markup = home_kb(user_id)
        if message.text is None or not engine_video_url:
            try:
                if message.text is None:
                    await message.edit_caption(caption=text, reply_markup=markup)
                else:
                    await message.edit_text(text, reply_markup=markup)
                return
            except TelegramBadRequest as exc:
                if "message is not modified" in str(exc).lower():
                    return
        try:
            await message.delete()
        except TelegramBadRequest:
            pass
        await _send_home_video_to(message, text)

    @dp.message(F.text.startswith("/start"))
    async def start(message: Message) -> None:
        if message.from_user:
            states.pop(message.from_user.id, None)
        caption = _home_text(message.from_user.first_name if message.from_user else None)
        await _send_home_video_to(message, caption)

    @dp.callback_query(F.data.startswith("menu:"))
    async def menu(query: CallbackQuery) -> None:
        if not query.from_user or not query.data:
            return
        action = query.data.split(":", 1)[1]
        if action == "help":
            await _edit(query, HELP, BACK_HOME)
        elif action == "back_home":
            states.pop(query.from_user.id, None)
            await _show_home(query)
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

    # ── Bot action router ──────────────────────────────────────────────────
    @dp.callback_query(F.data.startswith("bot:"))
    async def bot_actions(query: CallbackQuery) -> None:
        if not query.from_user or not query.data:
            return
        parts = query.data.split(":")
        action = parts[1]
        try:
            bot_id = int(parts[2])
        except (IndexError, ValueError):
            await query.answer("invalid bot", show_alert=True)
            return
        async with sessions() as session:
            owner = await session.scalar(select(User).where(User.telegram_id == query.from_user.id))
            record = await session.get(ManagedBot, bot_id)
            if not owner or not record or record.owner_id != owner.id:
                await query.answer("that's not your bot bestie 🚫", show_alert=True)
                return

            if action == "settings":
                await _edit(query, SETTINGS_TEXT.format(username=record.bot_username), settings_kb(bot_id, record))

            elif action == "set_dest":
                states[query.from_user.id] = ("destination", bot_id)
                dest_rows = [[("💬 keep in my dms", f"bot:set_dest_dm:{bot_id}")]]
                if record.use_topics:
                    dest_rows.append([("🧵 topics: ON → turn OFF", f"bot:toggle_topics:{bot_id}")])
                else:
                    dest_rows.append([("🧊 topics: OFF → turn ON (forum only)", f"bot:toggle_topics:{bot_id}")])
                dest_rows.append([("🔙 back", f"bot:settings:{bot_id}")])
                await _edit(query, SET_DEST_TEXT.format(username=record.bot_username), kb(*dest_rows))

            elif action == "set_dest_dm":
                record.forward_chat_id = query.from_user.id
                record.use_topics = False
                await session.commit()
                states.pop(query.from_user.id, None)
                await _edit(query, "✅ dm mode locked in 📥", settings_kb(bot_id, record))

            elif action == "toggle_topics":
                record.use_topics = not record.use_topics
                await session.commit()
                label = "ON — one forum thread per customer 🧵" if record.use_topics else "OFF — plain forward mode 📨"
                await _edit(query, f"✅ topics toggled: {label}", settings_kb(bot_id, record))

            elif action == "lang":
                await _edit(query, LANG_TEXT, kb(
                    [("🇬🇧 english", f"bot:lang_set:{bot_id}:en")],
                    [("🇮🇳 hindi", f"bot:lang_set:{bot_id}:hi")],
                    [("🔙 back", f"bot:settings:{bot_id}")],
                ))

            elif action == "lang_set" and len(parts) == 4 and parts[3] in {"en", "hi"}:
                record.language = parts[3]
                await session.commit()
                await _edit(query, "✅ language updated 🗣️", settings_kb(bot_id, record))

            elif action == "set_start":
                states[query.from_user.id] = ("start_template", bot_id)
                await _edit(query, SET_START_TEXT, kb([("🔙 back", f"bot:settings:{bot_id}")]))

            elif action == "set_welcome":
                states[query.from_user.id] = ("welcome_template", bot_id)
                await _edit(query, SET_WELCOME_TEXT, kb([("🔙 back", f"bot:settings:{bot_id}")]))

            elif action == "toggle_reaction":
                record.delivered_reaction = not record.delivered_reaction
                await session.commit()
                label = "ON 👌" if record.delivered_reaction else "OFF"
                await _edit(query, f"✅ delivered reaction: {label}", settings_kb(bot_id, record))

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
                await _edit(query, "🗑 video removed — text-only /start ✨", settings_kb(bot_id, record))

            elif action == "admins":
                await show_admins(query, sessions, bot_id)

            elif action == "canned":
                await show_canned(query, sessions, bot_id)

            elif action == "blocks":
                await show_blocks(query, sessions, bot_id)

            elif action == "stats":
                await show_stats(query, sessions, bot_id)

            elif action == "toggle_run":
                if record.status == "active":
                    record.status = "disabled"
                    await session.commit()
                    await manager.stop(bot_id)
                    await _edit(query, "⏹ bot stopped — polling paused. tap start to bring it back 💤",
                                settings_kb(bot_id, record))
                else:
                    record.status = "active"
                    await session.commit()
                    try:
                        await manager.start(bot_id, record.bot_token)
                        await _edit(query, "▶️ bot started — it's live and listening again 🚀",
                                    settings_kb(bot_id, record))
                    except Exception:
                        record.status = "disabled"
                        await session.commit()
                        log.exception("Failed to start bot id=%s from UI", bot_id)
                        await _edit(query,
                                    "❌ couldn't start the bot — the token may be invalid. "
                                    "reconnect with a fresh token from @BotFather 🔑",
                                    settings_kb(bot_id, record))

            elif action == "delete_confirm":
                uname = record.bot_username
                await _edit(
                    query,
                    f"⚠️ <b>delete @{uname}?</b>\n\n"
                    "this permanently removes the bot and everything tied to it — team admins, "
                    "blocked users, canned replies and stats. this <b>cannot</b> be undone.\n\n"
                    "your bot token stays valid, so you can always reconnect later 🔐",
                    kb([("✅ yes, delete it", f"bot:delete_do:{bot_id}")],
                       [("🔙 cancel", f"bot:delete_cancel:{bot_id}")]),
                )

            elif action == "delete_cancel":
                await _edit(query, SETTINGS_TEXT.format(username=record.bot_username),
                            settings_kb(bot_id, record))

            elif action == "delete_do":
                uname = record.bot_username
                await manager.stop(bot_id)
                async with sessions() as dbsession:
                    rec = await dbsession.get(ManagedBot, bot_id)
                    if rec and rec.owner_id == owner.id:
                        await dbsession.delete(rec)
                        await dbsession.commit()
                states.pop(query.from_user.id, None)
                await _edit(
                    query,
                    f"🗑 @{uname} deleted for good. reconnect anytime with the token 🔐",
                    BACK_HOME,
                )

        # Sub-actions that need their own lookup
        if action == "admin_add":
            states[query.from_user.id] = ("add_admin", bot_id)
            await _edit(query, ADD_ADMIN_TEXT, kb([("🔙 back", f"bot:admins:{bot_id}")]))
        elif action == "canned_add":
            states[query.from_user.id] = ("add_canned", bot_id)
            await _edit(query, ADD_CANNED_TEXT, kb([("🔙 back", f"bot:canned:{bot_id}")]))
        elif action.startswith("admin_rm:"):
            try:
                admin_tid = int(action.split(":", 1)[1])
            except ValueError:
                return
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == query.from_user.id))
                rec = await session.get(ManagedBot, bot_id)
                if not owner or not rec or rec.owner_id != owner.id:
                    return
                row = await session.scalar(
                    select(BotAdmin).where(BotAdmin.bot_id == bot_id, BotAdmin.telegram_id == admin_tid)
                )
                if row:
                    await session.delete(row)
                    await session.commit()
            await show_admins(query, sessions, bot_id)
        elif action.startswith("canned_rm:"):
            slug = action.split(":", 1)[1]
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == query.from_user.id))
                rec = await session.get(ManagedBot, bot_id)
                if not owner or not rec or rec.owner_id != owner.id:
                    return
                row = await session.scalar(
                    select(CannedReply).where(CannedReply.bot_id == bot_id, CannedReply.slug == slug)
                )
                if row:
                    await session.delete(row)
                    await session.commit()
            await show_canned(query, sessions, bot_id)
        elif action.startswith("unblock:"):
            try:
                uid = int(action.split(":", 1)[1])
            except ValueError:
                return
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == query.from_user.id))
                rec = await session.get(ManagedBot, bot_id)
                if not owner or not rec or rec.owner_id != owner.id:
                    return
                row = await session.scalar(
                    select(BlockedUser).where(BlockedUser.bot_id == bot_id, BlockedUser.user_id == uid)
                )
                if row:
                    await session.delete(row)
                    await session.commit()
            await show_blocks(query, sessions, bot_id)

    # ── Settings sub-pages ─────────────────────────────────────────────────
    async def show_admins(query: CallbackQuery, sessions: async_sessionmaker[AsyncSession], bot_id: int) -> None:
        async with sessions() as session:
            owner = await session.scalar(select(User).where(User.telegram_id == (query.from_user.id if query.from_user else 0)))
            rec = await session.get(ManagedBot, bot_id)
            if not owner or not rec or rec.owner_id != owner.id:
                return
            admins = (await session.scalars(select(BotAdmin).where(BotAdmin.bot_id == bot_id))).all()
        lines = ["👥 <b>team admins</b>\n", "👑 you (owner)"]
        rows: list[list[tuple[str, str]]] = []
        for a in admins:
            name = html.escape(a.display_name or str(a.telegram_id))
            lines.append(f"• <code>{a.telegram_id}</code> — {name}")
            rows.append([(f"❌ remove {a.telegram_id}", f"bot:admin_rm:{bot_id}:{a.telegram_id}")])
        rows.append([("➕ add admin", f"bot:admin_add:{bot_id}")])
        rows.append([("🔙 back", f"bot:settings:{bot_id}")])
        await _edit(query, "\n".join(lines), kb(*rows))

    async def show_canned(query: CallbackQuery, sessions: async_sessionmaker[AsyncSession], bot_id: int) -> None:
        async with sessions() as session:
            owner = await session.scalar(select(User).where(User.telegram_id == (query.from_user.id if query.from_user else 0)))
            rec = await session.get(ManagedBot, bot_id)
            if not owner or not rec or rec.owner_id != owner.id:
                return
            items = (await session.scalars(select(CannedReply).where(CannedReply.bot_id == bot_id))).all()
        lines = ["💬 <b>canned replies</b>\n", "use <code>/r slug</code> when replying to a customer.\n"]
        rows: list[list[tuple[str, str]]] = []
        if not items:
            lines.append("(none yet)")
        for c in items:
            preview = html.escape(c.text[:40] + ("…" if len(c.text) > 40 else ""))
            lines.append(f"• <code>/{c.slug}</code> — {preview}")
            rows.append([(f"❌ del /{c.slug}", f"bot:canned_rm:{bot_id}:{c.slug}")])
        rows.append([("➕ add reply", f"bot:canned_add:{bot_id}")])
        rows.append([("🔙 back", f"bot:settings:{bot_id}")])
        await _edit(query, "\n".join(lines), kb(*rows))

    async def show_blocks(query: CallbackQuery, sessions: async_sessionmaker[AsyncSession], bot_id: int) -> None:
        async with sessions() as session:
            owner = await session.scalar(select(User).where(User.telegram_id == (query.from_user.id if query.from_user else 0)))
            rec = await session.get(ManagedBot, bot_id)
            if not owner or not rec or rec.owner_id != owner.id:
                return
            items = (await session.scalars(select(BlockedUser).where(BlockedUser.bot_id == bot_id))).all()
        lines = ["🚫 <b>blocked users</b>\n"]
        rows: list[list[tuple[str, str]]] = []
        if not items:
            lines.append("(no blocked users 🌸)")
        for b in items:
            reason = html.escape(b.reason or "")
            lines.append(f"• <code>{b.user_id}</code> {reason}")
            rows.append([(f"✅ unblock {b.user_id}", f"bot:unblock:{bot_id}:{b.user_id}")])
        rows.append([("🔙 back", f"bot:settings:{bot_id}")])
        await _edit(query, "\n".join(lines), kb(*rows))

    async def show_stats(query: CallbackQuery, sessions: async_sessionmaker[AsyncSession], bot_id: int) -> None:
        async with sessions() as session:
            rec = await session.get(ManagedBot, bot_id)
            if not rec:
                return
            total_sessions = await session.scalar(
                select(func.count(MessageSession.id)).where(MessageSession.bot_id == bot_id)
            )
            unique_users = await session.scalar(
                select(func.count(func.distinct(MessageSession.user_id))).where(MessageSession.bot_id == bot_id)
            )
            # All date math runs server-side so we don't drift across time zones.
            today_row = (await session.execute(
                select(BotStat).where(
                    BotStat.bot_id == bot_id,
                    BotStat.day >= func.date_trunc("day", func.now()),
                )
            )).scalar_one_or_none()
            sev = (await session.execute(
                select(func.coalesce(func.sum(BotStat.received), 0),
                       func.coalesce(func.sum(BotStat.replied), 0))
                .where(
                    BotStat.bot_id == bot_id,
                    BotStat.day >= func.date_trunc("day", func.now() - text("INTERVAL '7 days'")),
                )
            )).one()
            r7, p7 = sev
        today_r = today_row.received if today_row else 0
        today_p = today_row.replied if today_row else 0
        text = (
            f"📊 <b>@{rec.bot_username} stats</b>\n\n"
            f"👥 unique customers: {unique_users or 0}\n"
            f"📨 total messages in: {total_sessions or 0}\n"
            f"📬 today — in: {today_r} / replies: {today_p}\n"
            f"🗓 last 7 days — in: {r7} / replies: {p7}\n"
        )
        await _edit(query, text, kb([("🔙 back", f"bot:settings:{bot_id}")]))

    # ── Free-text input states ─────────────────────────────────────────────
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
                await message.answer("nah, i need a <b>forwarded message</b> from the group/channel — that's how i find it 🔁")
                return
            chat_id, title = source
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if owner and record and record.owner_id == owner.id:
                    record.forward_chat_id = chat_id
                    await session.commit()
                    states.pop(message.from_user.id, None)
                    await message.answer(f"✅ locked in — messages land in: {title} 📥")
            return

        if kind == "start_template":
            if not message.text:
                await message.answer("words only for this one ✍️")
                return
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if owner and record and record.owner_id == owner.id:
                    record.start_template = None if message.text.strip() == "-" else message.text
                    await session.commit()
                    states.pop(message.from_user.id, None)
                    await message.answer("✅ /start message saved 💅")
            return

        if kind == "welcome_template":
            if not message.text:
                await message.answer("text only ✍️")
                return
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if owner and record and record.owner_id == owner.id:
                    txt = message.text.strip()
                    if txt.lower() == "off":
                        record.welcome_template = WELCOME_DISABLED
                    elif txt == "-":
                        record.welcome_template = None
                    else:
                        record.welcome_template = txt
                    await session.commit()
                    states.pop(message.from_user.id, None)
                    msg = "✅ welcome disabled 🙊" if record.welcome_template == WELCOME_DISABLED else "✅ welcome message saved 🙌"
                    await message.answer(msg)
            return

        if kind == "start_video":
            if not message.text:
                await message.answer("❌ i need the <b>link</b>, not the video. upload at https://imglink.cc 🔗")
                return
            try:
                url = normalize_video_url(message.text)
            except VideoUrlError as exc:
                if exc.args and exc.args[0] == "not_direct":
                    await message.answer("❌ only imglink.cc links allowed — upload at https://imglink.cc 🔗")
                else:
                    await message.answer("❌ paste a proper https:// url 🔗")
                return
            reason = await probe_video_url(url)
            if reason:
                await message.answer(f"❌ link check failed: {reason} 🙏")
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
                await message.answer(
                    f"✅ start video locked in 🎬  @{record.bot_username} is ready.",
                    reply_markup=kb([("⚙️ back to settings", f"bot:settings:{record.id}")]),
                )
            return

        if kind == "add_admin":
            origin = message.forward_origin
            tid: int | None = None
            name: str | None = None
            if origin:
                sender = getattr(origin, "sender_user", None)
                if sender:
                    tid = sender.id
                    name = sender.full_name
            if tid is None:
                await message.answer("i need a <b>forwarded message</b> from the person you want to add 🙃")
                return
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if not owner or not record or record.owner_id != owner.id:
                    states.pop(message.from_user.id, None)
                    return
                if tid == message.from_user.id:
                    await message.answer("that's you bestie — you're already the owner 👑")
                    return
                existing = await session.scalar(
                    select(BotAdmin).where(BotAdmin.bot_id == bot_id, BotAdmin.telegram_id == tid)
                )
                if existing:
                    await message.answer("they're already an admin 🫡")
                else:
                    session.add(BotAdmin(bot_id=bot_id, telegram_id=tid, display_name=name))
                    await session.commit()
                    await message.answer(f"✅ added <code>{tid}</code> as admin 🙌")
                states.pop(message.from_user.id, None)
            return

        if kind == "add_canned":
            if not message.text or "|" not in message.text:
                await message.answer("format: <code>slug | reply text</code> — check the example 🙏")
                return
            slug, text = message.text.split("|", 1)
            slug = slug.strip().lower()
            text = text.strip()
            if not slug or not text:
                await message.answer("slug or text can't be empty 🙃")
                return
            if len(slug) > 32 or any(c.isspace() for c in slug):
                await message.answer("slug must be ≤ 32 chars and contain no spaces 🙏")
                return
            async with sessions() as session:
                owner = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
                record = await session.get(ManagedBot, bot_id) if bot_id else None
                if not owner or not record or record.owner_id != owner.id:
                    states.pop(message.from_user.id, None)
                    return
                existing = await session.scalar(
                    select(CannedReply).where(CannedReply.bot_id == bot_id, CannedReply.slug == slug)
                )
                if existing:
                    existing.text = text
                else:
                    session.add(CannedReply(bot_id=bot_id, slug=slug, text=text))
                await session.commit()
                states.pop(message.from_user.id, None)
                await message.answer(f"✅ saved <code>/{slug}</code> 💬")
            return


def settings_kb(bot_id: int, record: ManagedBot | None = None) -> InlineKeyboardMarkup:
    return kb(
        [("📍 destination / topics", f"bot:set_dest:{bot_id}")],
        [("🌐 language", f"bot:lang:{bot_id}")],
        [("✉️ /start message", f"bot:set_start:{bot_id}"),
         ("👋 welcome after msg", f"bot:set_welcome:{bot_id}")],
        [(f"{'🟢' if (record and record.delivered_reaction) else '⚪'} delivered 👌",
          f"bot:toggle_reaction:{bot_id}"),
         ("🎬 start video", f"bot:set_video:{bot_id}")],
        [("👥 team admins", f"bot:admins:{bot_id}"),
         ("💬 canned replies", f"bot:canned:{bot_id}")],
        [("🚫 blocked users", f"bot:blocks:{bot_id}"),
         ("📊 bot stats", f"bot:stats:{bot_id}")],
        [(f"{'⏹ stop bot' if (record and record.status == 'active') else '▶️ start bot'}",
          f"bot:toggle_run:{bot_id}")],
        [("🗑 delete bot", f"bot:delete_confirm:{bot_id}")],
        [("🔙 back to my bots", "menu:manage")],
    )


async def show_manage(query: CallbackQuery, sessions: async_sessionmaker[AsyncSession]) -> None:
    if not query.from_user:
        return
    async with sessions() as session:
        owner = await session.scalar(select(User).where(User.telegram_id == query.from_user.id))
        records = [] if not owner else (await session.scalars(select(ManagedBot).where(ManagedBot.owner_id == owner.id))).all()
    if not records:
        await _edit(query, "no bots connected yet 😴 hit <b>connect</b> and let's go ⏱️",
                    kb([("🔌 connect your first bot", "menu:connect")], [("🔙 back to home", "menu:back_home")]))
    else:
        rows = [[(f"{'🟢' if r.status=='active' else '⚫'} @{r.bot_username}", f"bot:settings:{r.id}")] for r in records]
        rows.append([("🔙 back to home", "menu:back_home")])
        await _edit(query, "🤖 your bot squad — tap one to open settings:", kb(*rows))
