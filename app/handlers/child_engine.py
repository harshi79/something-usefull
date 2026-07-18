from __future__ import annotations

import logging
import time

from aiogram import Dispatcher, F
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReactionTypeEmoji,
)
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import (
    BlockedUser,
    BotAdmin,
    BotStat,
    CannedReply,
    ManagedBot,
    MessageSession,
)
from app.services.albums import AlbumBuffer
from app.services.metrics import BLOCKED, RATE_LIMITED, REPLIED, RELAYED, RELAY_LATENCY
from app.services.rate_limit import RateLimiter
from app.services.templates import WELCOME_DISABLED, render_start, render_welcome, welcome_enabled
from app.services.threads import THREAD_START, ensure_thread

log = logging.getLogger(__name__)

BRANDING = "\n\n—\nPowered by @YoriGramBot"
BRAND_KB = InlineKeyboardMarkup(
    inline_keyboard=[[InlineKeyboardButton(text="✨ create your own", url="https://t.me/YoriGramBot")]]
)

# Actions the owner can invoke by reply in the destination chat.
ADMIN_CMDS = {"/block", "/unblock", "/info"}


def _strip_bot_username(t: str) -> str:
    """Drop @BotName suffix from commands like /block@mybot."""
    if "@" in t:
        t = t.split("@", 1)[0]
    return t


def register_child_handlers(
    dp: Dispatcher,
    sessions: async_sessionmaker[AsyncSession],
    bot_id: int,
    album_buffer: AlbumBuffer,
    rate_limiter: RateLimiter,
) -> None:
    # Per-bot file_id cache for the owner's start video.
    video_cache: dict[str, str] = {}

    async def get_bot() -> ManagedBot | None:
        async with sessions() as session:
            return await session.get(ManagedBot, bot_id)

    async def lookup_session_by_forwarded(forwarded_id: int) -> MessageSession | None:
        async with sessions() as session:
            return await session.scalar(
                select(MessageSession)
                .where(
                    MessageSession.bot_id == bot_id,
                    MessageSession.forwarded_message_id == forwarded_id,
                )
                .order_by(MessageSession.id.desc())
            )

    async def has_prior_session(user_id: int) -> bool:
        async with sessions() as session:
            row = await session.scalar(
                select(MessageSession.id)
                .where(MessageSession.bot_id == bot_id, MessageSession.user_id == user_id)
                .limit(1)
            )
            return row is not None

    async def open_session(
        record: ManagedBot,
        user_id: int,
        first_message: Message,
    ) -> tuple[int | None, int]:
        """Create a fresh thread/forward anchor for a new customer conversation.

        Returns (thread_id, forwarded_message_id) where forwarded_message_id
        corresponds to the (first) relayed customer message in the destination.
        Does NOT record the first message itself — caller is responsible for
        forwarding and recording it (to avoid double-sending).
        """
        thread_id: int | None = None
        anchor_id: int | None = None
        if record.use_topics:
            user = first_message.from_user
            thread_id = await ensure_thread(
                first_message.bot,
                record.forward_chat_id,
                user.mention_html() if user else str(user_id),
                user_id,
            )
        try:
            if thread_id:
                header = await first_message.bot.send_message(
                    chat_id=record.forward_chat_id,
                    message_thread_id=thread_id,
                    text=THREAD_START.format(
                        mention=first_message.from_user.mention_html() if first_message.from_user else "(unknown)",
                        uid=user_id,
                    ),
                )
                anchor_id = header.message_id
        except Exception:
            log.exception("Could not open thread for child bot id=%s user=%s", bot_id, user_id)
            raise
        return thread_id, anchor_id or 0

    async def bump_stat(field: str, n: int = 1) -> None:
        async with sessions() as session:
            # Use server-side date_trunc for "today" in UTC (consistent with BotStat.day default).
            today = func.date_trunc("day", func.now())
            tomorrow = today + text("INTERVAL '1 day'")
            row = (await session.execute(
                select(BotStat).where(
                    BotStat.bot_id == bot_id,
                    BotStat.day >= today,
                    BotStat.day < tomorrow,
                )
            )).scalar_one_or_none()
            if row is None:
                row = BotStat(bot_id=bot_id, day=today)
                session.add(row)
                await session.flush()
            setattr(row, field, getattr(row, field) + n)
            await session.commit()

    # ── /start ─────────────────────────────────────────────────────────────
    @dp.message(F.text.startswith("/start"))
    async def start(message: Message) -> None:
        if message.chat.type != ChatType.PRIVATE or not message.from_user:
            return
        record = await get_bot()
        if not record or record.status != "active":
            return
        # Silently drop /start from blocked users.
        async with sessions() as session:
            blocked = await session.scalar(
                select(BlockedUser).where(BlockedUser.bot_id == bot_id, BlockedUser.user_id == message.from_user.id)
            )
        if blocked:
            return
        text = render_start(record.start_template, record.language, message.from_user) + BRANDING
        if record.start_video_url:
            try:
                sent = await message.answer_video(
                    video=video_cache.get(record.start_video_url, record.start_video_url),
                    caption=text,
                    reply_markup=BRAND_KB,
                )
                if sent.video and record.start_video_url not in video_cache:
                    video_cache[record.start_video_url] = sent.video.file_id
                return
            except Exception:
                log.exception("Could not send custom start video for child bot id=%s; using text", bot_id)
        await message.answer(text, reply_markup=BRAND_KB)

    # ── Typing relay ──────────────────────────────────────────────────────
    @dp.message(F.chat.type == ChatType.PRIVATE, F.from_user.is_bot == False)  # noqa: E712
    async def relay(message: Message) -> None:
        if not message.from_user:
            return
        record = await get_bot()
        if not record or record.status != "active":
            return

        # Owner/team replies from the destination.
        if message.chat.id == record.forward_chat_id:
            await handle_owner_reply(message, record)
            return

        # Public groups/supergroups where the bot is added: ignore unless DM.
        if message.chat.type != ChatType.PRIVATE:
            return
        if message.from_user.is_bot:
            return

        user_id = message.from_user.id

        # Block check.
        async with sessions() as session:
            blocked = await session.scalar(
                select(BlockedUser).where(BlockedUser.bot_id == bot_id, BlockedUser.user_id == user_id)
            )
        if blocked:
            BLOCKED.labels(str(bot_id)).inc()
            await bump_stat("blocked")
            return

        # Rate limit check.
        if not await rate_limiter.hit(bot_id, user_id):
            RATE_LIMITED.labels(str(bot_id)).inc()
            return

        start = time.monotonic()

        is_first = not await has_prior_session(user_id)

        async def post_relay(msgs: list[Message], thread_id: int | None, new_session: bool) -> None:
            """Common post-forward work: delivered reaction + first-message welcome."""
            await bump_stat("received", len(msgs))
            RELAYED.labels(str(bot_id)).inc(len(msgs))
            RELAY_LATENCY.observe(time.monotonic() - start)
            if record.delivered_reaction and msgs:
                try:
                    await msgs[-1].react([ReactionTypeEmoji(emoji="👌")])
                except Exception:
                    pass
            if new_session and welcome_enabled(record.welcome_template) and msgs:
                w = render_welcome(
                    record.welcome_template if record.welcome_template not in (None, WELCOME_DISABLED) else None,
                    record.language, msgs[0].from_user,
                )
                if w:
                    await msgs[-1].answer(w)

        async def open_for(msgs: list[Message]) -> tuple[int | None, dict]:
            """Open a thread if it's the first message for this user."""
            tid: int | None = None
            send_kw: dict = {}
            if is_first and record.use_topics:
                try:
                    tid, _header_id = await open_session(record, user_id, msgs[0])
                except Exception:
                    raise
            elif is_first:
                # No threads needed but we still mark the session by the first forward.
                tid = None
            else:
                # Reuse the existing thread_id if any.
                async with sessions() as s:
                    prev = await s.scalar(
                        select(MessageSession)
                        .where(MessageSession.bot_id == bot_id, MessageSession.user_id == user_id)
                        .order_by(MessageSession.id.desc())
                    )
                if prev:
                    tid = prev.thread_id
            if tid:
                send_kw["message_thread_id"] = tid
            return tid, send_kw

        # If it's part of an album, buffer and flush together.
        if message.media_group_id:
            key = (bot_id, user_id, message.media_group_id)

            async def flush_album(msgs: list[Message]) -> None:
                try:
                    thread_id, send_kw = await open_for(msgs)
                except Exception:
                    await msgs[0].answer("ugh, your message didn't go through 😭 try again in a bit?")
                    return
                fwd_ids: list[int] = []
                for m in msgs:
                    try:
                        fwd = await m.bot.forward_message(
                            record.forward_chat_id, m.chat.id, m.message_id, **send_kw
                        )
                        fwd_ids.append(fwd.message_id)
                    except Exception:
                        log.exception("Album forward partial-failure bot=%s user=%s", bot_id, user_id)
                async with sessions() as s:
                    for m, fid in zip(msgs, fwd_ids):
                        s.add(MessageSession(
                            bot_id=bot_id, user_id=user_id,
                            original_message_id=m.message_id,
                            forwarded_message_id=fid,
                            media_group_id=m.media_group_id,
                            thread_id=thread_id,
                        ))
                    await s.commit()
                await post_relay(msgs, thread_id, is_first)

            buffered = await album_buffer.add(key, message, flush_album)
            if buffered:
                return

        # Single message path.
        try:
            thread_id, send_kw = await open_for([message])
        except Exception:
            log.exception("Could not open session for child bot id=%s", bot_id)
            await message.answer("ugh, your message didn't go through 😭 it's us, not you — try again in a bit?")
            return
        try:
            fwd = await message.bot.forward_message(
                record.forward_chat_id, message.chat.id, message.message_id, **send_kw
            )
        except Exception:
            log.exception("Could not relay message for child bot id=%s", bot_id)
            await message.answer("ugh, your message didn't go through 😭 it's us, not you — try again in a bit?")
            return
        async with sessions() as s:
            s.add(MessageSession(
                bot_id=bot_id, user_id=user_id,
                original_message_id=message.message_id,
                forwarded_message_id=fwd.message_id,
                media_group_id=message.media_group_id,
                thread_id=thread_id,
            ))
            await s.commit()
        await post_relay([message], thread_id, is_first)

    async def handle_owner_reply(message: Message, record: ManagedBot) -> None:
        """Handle messages that arrive in the destination chat (owner or team)."""
        # Resolve which customer this reply is for.
        thread_id = message.message_thread_id
        target_user: int | None = None
        reply_to = message.reply_to_message

        # Forum topic → pinned user by thread.
        if thread_id and record.use_topics:
            async with sessions() as session:
                row = await session.scalar(
                    select(MessageSession).where(
                        MessageSession.bot_id == bot_id,
                        MessageSession.thread_id == thread_id,
                    ).order_by(MessageSession.id.asc())
                )
            if row:
                target_user = row.user_id

        # Reply-to-forwards → classic mode.
        if target_user is None and reply_to:
            ms = await lookup_session_by_forwarded(reply_to.message_id)
            if ms:
                target_user = ms.user_id

        if not message.from_user:
            return
        sender_id = message.from_user.id

        # Admin / owner commands in the destination.
        cmd0 = message.text.split()[0] if message.text else ""
        cmd0 = _strip_bot_username(cmd0)
        if cmd0 in ADMIN_CMDS:
            async with sessions() as s:
                allowed = (sender_id == record.owner_id) or (
                    await s.scalar(
                        select(BotAdmin).where(BotAdmin.bot_id == bot_id, BotAdmin.telegram_id == sender_id)
                    ) is not None
                )
            if allowed:
                await admin_command(cmd0.lstrip("/"), message, target_user)
            return

        # /r <slug> → canned reply.
        if cmd0 == "/r" or cmd0.startswith("/r@"):
            parts = message.text.split(maxsplit=1)
            if len(parts) == 2 and target_user:
                async with sessions() as session:
                    canned = await session.scalar(
                        select(CannedReply).where(CannedReply.bot_id == bot_id, CannedReply.slug == parts[1].strip())
                    )
                if canned:
                    try:
                        await message.bot.send_message(target_user, canned.text)
                        await message.react([ReactionTypeEmoji(emoji="✅")])
                        await bump_stat("replied")
                        REPLIED.labels(str(bot_id)).inc()
                    except Exception:
                        log.exception("Canned reply failed bot=%s", bot_id)
                else:
                    try:
                        await message.reply("no canned reply with that slug 🙃")
                    except Exception:
                        pass
            return

        if target_user is None:
            return
        # Don't forward owner's /commands to users.
        if message.text and message.text.startswith("/"):
            return
        # Only owner/admins can actually reply to customers.
        async with sessions() as session:
            admin_row = await session.scalar(
                select(BotAdmin).where(BotAdmin.bot_id == bot_id, BotAdmin.telegram_id == sender_id)
            )
        is_admin_result = (sender_id == record.owner_id) or (admin_row is not None)
        if not is_admin_result:
            return
        try:
            await message.copy_to(chat_id=target_user)
            await bump_stat("replied")
            REPLIED.labels(str(bot_id)).inc()
        except TelegramForbiddenError:
            try:
                await message.reply("user blocked the bot 🥲 can't deliver.")
            except Exception:
                pass
        except Exception:
            log.exception("Reply delivery failed bot=%s user=%s", bot_id, target_user)

    async def admin_command(action: str, message: Message, target_user: int | None) -> None:
        if not target_user:
            await _reply(message, "reply inside a customer's thread/message so i know who this is about 🫡")
            return
        async with sessions() as session:
            if action == "block":
                existing = await session.scalar(
                    select(BlockedUser).where(BlockedUser.bot_id == bot_id, BlockedUser.user_id == target_user)
                )
                if not existing:
                    session.add(BlockedUser(bot_id=bot_id, user_id=target_user))
                    await session.commit()
                    rate_limiter.clear(bot_id, target_user)
                await _reply(message, f"🚫 blocked user <code>{target_user}</code>")
            elif action == "unblock":
                row = await session.scalar(
                    select(BlockedUser).where(BlockedUser.bot_id == bot_id, BlockedUser.user_id == target_user)
                )
                if row:
                    await session.delete(row)
                    await session.commit()
                await _reply(message, f"✅ unblocked user <code>{target_user}</code>")
            elif action == "info":
                ms_count = await session.scalar(
                    select(func.count(MessageSession.id)).where(
                        MessageSession.bot_id == bot_id, MessageSession.user_id == target_user
                    )
                )
                blocked_row = await session.scalar(
                    select(BlockedUser).where(BlockedUser.bot_id == bot_id, BlockedUser.user_id == target_user)
                )
                await _reply(
                    message,
                    f"🪪 <b>user info</b>\nid: <code>{target_user}</code>\nmessages: {ms_count or 0}\n"
                    f"blocked: {'yes' if blocked_row else 'no'}",
                )

    # ── Edit sync: customer edits → update the forwarded copy (best-effort) ─
    @dp.edited_message()
    async def sync_edits(edited: Message) -> None:
        if not edited.from_user:
            return
        record = await get_bot()
        if not record or record.status != "active":
            return

        # Owner/team edited their reply → edit the user-side copy.
        if edited.chat.id == record.forward_chat_id:
            if not edited.text:
                return  # can't edit media copy reliably
            thread_id = edited.message_thread_id
            target: int | None = None
            if thread_id and record.use_topics:
                async with sessions() as session:
                    row = await session.scalar(
                        select(MessageSession).where(
                            MessageSession.bot_id == bot_id, MessageSession.thread_id == thread_id
                        ).order_by(MessageSession.id.asc())
                    )
                if row:
                    target = row.user_id
            # reply-to-forwarded mapping
            if target is None and edited.reply_to_message:
                ms = await lookup_session_by_forwarded(edited.reply_to_message.message_id)
                if ms:
                    target = ms.user_id
            if target:
                try:
                    # Edit the last bot-sent message to the user — approximate (users may have
                    # sent messages in between). Good enough for a quick typo fix.
                    # There is no reliable mapping of owner reply → sent message without storing
                    # another pair of IDs; for now we just send the edited text as a new message.
                    await edited.bot.send_message(target, f"✏️ <i>(edited)</i>\n{edited.text}")
                except Exception:
                    log.exception("Owner-edit sync failed bot=%s", bot_id)
            return

        # Customer edited their message → edit the forwarded copy text.
        if edited.chat.type != ChatType.PRIVATE:
            return
        async with sessions() as session:
            row = await session.scalar(
                select(MessageSession).where(
                    MessageSession.bot_id == bot_id,
                    MessageSession.user_id == edited.from_user.id,
                    MessageSession.original_message_id == edited.message_id,
                ).order_by(MessageSession.id.desc())
            )
        if not row:
            return
        if not edited.text:
            return
        try:
            await edited.bot.edit_message_text(
                f"✏️ <i>(edited)</i>\n{edited.text}",
                chat_id=record.forward_chat_id,
                message_id=row.forwarded_message_id,
                reply_markup=None,
            )
        except TelegramBadRequest:
            # Media-origin forwards can't be edited into text; append an edit note.
            try:
                send_kw: dict = {}
                if row.thread_id:
                    send_kw["message_thread_id"] = row.thread_id
                await edited.bot.send_message(
                    record.forward_chat_id,
                    f"✏️ customer edited: {edited.text}",
                    reply_to_message_id=row.forwarded_message_id,
                    **send_kw,
                )
            except Exception:
                log.exception("Edit-append failed bot=%s", bot_id)


async def _reply(message: Message, text: str) -> None:
    try:
        await message.reply(text)
    except Exception:
        pass
