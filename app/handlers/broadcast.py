from __future__ import annotations

import asyncio
import logging

from aiogram import Dispatcher, F
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import func, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import BroadcastLog, ManagedBot, MessageSession, User
from app.services.metrics import BROADCASTS

log = logging.getLogger(__name__)


def _cmd(text: str | None) -> str:
    """Normalise commands so /cmd@botusername and /cmd  extra args both work."""
    if not text:
        return ""
    head = text.split(maxsplit=1)[0]
    if "@" in head:
        head = head.split("@", 1)[0]
    return head


def _owner_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 global stats", callback_data="owner:stats")],
        [InlineKeyboardButton(text="📣 broadcast to everyone", callback_data="owner:bcast:all")],
        [InlineKeyboardButton(text="🎯 broadcast per bot", callback_data="owner:bcast:perbot")],
    ])


def register_broadcast_handlers(
    dp: Dispatcher,
    sessions: async_sessionmaker[AsyncSession],
    owner_id: int,
    sleep_between: float = 0.08,
) -> None:

    async def _is_owner(message: Message) -> bool:
        return bool(message.from_user and message.from_user.id == owner_id)

    async def _global_stats() -> str:
        async with sessions() as session:
            bots = await session.scalar(
                select(func.count()).select_from(ManagedBot).where(ManagedBot.status == "active")
            )
            owners = await session.scalar(select(func.count()).select_from(User))
            relayed = await session.scalar(select(func.count()).select_from(MessageSession))
            customers = await session.scalar(
                select(func.count(func.distinct(MessageSession.user_id))).select_from(MessageSession)
            )
            # Last broadcast
            last = (await session.execute(
                select(BroadcastLog).order_by(BroadcastLog.id.desc()).limit(1)
            )).scalar_one_or_none()
        lines = [
            "📊 <b>yorigram stats</b>",
            f"🤖 active bots: {bots}",
            f"👑 engine users: {owners}",
            f"👥 unique customers across all bots: {customers or 0}",
            f"📨 messages relayed: {relayed}",
        ]
        if last:
            who = "everyone" if not last.bot_id else f"bot #{last.bot_id}"
            lines.append(f"🕓 last broadcast → {who}: ✅{last.success} 🚫{last.failed}")
        lines.append("metrics: <code>/metrics</code> on the health port")
        return "\n".join(lines)

    async def _collect_targets(target_bot_id: int | None) -> list[int]:
        """Return a de-duplicated list of Telegram IDs to broadcast to.

        * target_bot_id=None → union of (engine users) + (all customers of any
          active child bot from message_sessions). Owner is excluded.
        * target_bot_id=X   → distinct customers of that specific bot only.
        """
        async with sessions() as session:
            if target_bot_id is not None:
                ids = (await session.execute(
                    select(func.distinct(MessageSession.user_id))
                    .join(ManagedBot, ManagedBot.id == MessageSession.bot_id)
                    .where(MessageSession.bot_id == target_bot_id, ManagedBot.status == "active")
                )).scalars().all()
            else:
                engine_ids = select(User.telegram_id.label("tg_id"))
                customer_ids = (
                    select(func.distinct(MessageSession.user_id).label("tg_id"))
                    .join(ManagedBot, ManagedBot.id == MessageSession.bot_id)
                    .where(ManagedBot.status == "active")
                )
                ids = (await session.execute(
                    select(union_all(engine_ids, customer_ids).subquery().c.tg_id).distinct()
                )).scalars().all()
        return [tg for tg in ids if tg and tg != owner_id]

    async def _do_broadcast(
        message: Message,
        targets: list[int],
        source_chat_id: int,
        source_message_id: int,
        label: str,
        target_bot_id: int | None,
    ) -> None:
        if not targets:
            await message.answer("nobody to send to 😴")
            return
        status = await message.answer(f"🚀 broadcasting to {len(targets)} people {label}…")
        success = failed = 0
        for idx, target in enumerate(targets, start=1):
            try:
                await message.bot.copy_message(target, source_chat_id, source_message_id)
                success += 1
            except Exception:
                failed += 1
            if idx % 50 == 0 or idx == len(targets):
                try:
                    await status.edit_text(
                        f"🚀 broadcasting {label}… {idx}/{len(targets)}  "
                        f"(✅{success} 🚫{failed})"
                    )
                except Exception:
                    pass
            await asyncio.sleep(sleep_between)
        async with sessions() as session:
            session.add(BroadcastLog(
                bot_id=target_bot_id, total_targets=len(targets),
                success=success, failed=failed,
            ))
            await session.commit()
        BROADCASTS.inc()
        log.info("Broadcast done scope=%s total=%s success=%s failed=%s",
                 label, len(targets), success, failed)
        try:
            await status.edit_text(
                f"📢 <b>broadcast delivered</b> {label}\n"
                f"👥 targets: {len(targets)}\n"
                f"✅ reached: {success}\n"
                f"🚫 blocked / failed: {failed}"
            )
        except Exception:
            await message.answer(f"✅ done: {success} ok, {failed} failed")

    # ── /stats ──────────────────────────────────────────────────────────
    @dp.message(F.text, lambda m: _cmd(m.text) == "/stats")
    async def stats(message: Message) -> None:
        if not await _is_owner(message):
            return
        await message.answer(await _global_stats(), reply_markup=_owner_kb())

    # ── /bcast [@botusername] ──────────────────────────────────────────
    @dp.message(F.text, lambda m: _cmd(m.text) in {"/bcast", "/gbcast"})
    async def broadcast(message: Message) -> None:
        if not await _is_owner(message):
            return
        if not message.reply_to_message:
            await message.answer(
                "<b>how to broadcast</b> 📣\n"
                "• <code>/bcast</code> (reply)  → engine users + all child-bot customers\n"
                "• <code>/bcast @botusername</code> (reply) → customers of that one bot only\n\n"
                "or use the buttons below:",
                reply_markup=_owner_kb(),
            )
            return
        parts = (message.text or "").split()
        target_bot_id: int | None = None
        label = "(everyone)"
        if len(parts) >= 2 and parts[1].startswith("@"):
            uname = parts[1].lstrip("@").lower()
            async with sessions() as session:
                bot = await session.scalar(
                    select(ManagedBot).where(func.lower(ManagedBot.bot_username) == uname)
                )
            if not bot:
                await message.answer(f"no bot with username @{uname} 🤷")
                return
            target_bot_id = bot.id
            label = f"→ @{bot.bot_username}"
        targets = await _collect_targets(target_bot_id)
        src = message.reply_to_message
        await _do_broadcast(
            message, targets, message.chat.id, src.message_id,
            label=label, target_bot_id=target_bot_id,
        )

    # ── Owner panel callbacks ──────────────────────────────────────────
    @dp.callback_query(F.data.startswith("owner:"))
    async def owner_panel(query: CallbackQuery) -> None:
        if not query.from_user or query.from_user.id != owner_id:
            await query.answer("owner only 🚫", show_alert=True)
            return
        await query.answer()
        action = query.data.split(":", 1)[1] if ":" in query.data else ""
        if action == "stats":
            await query.message.answer(await _global_stats(), reply_markup=_owner_kb())
        elif action == "bcast:all":
            await query.message.answer(
                "📣 <b>broadcast to everyone</b>\n\n"
                "reply to the message you want to send with <code>/bcast</code> — "
                "i'll ship it to every engine user and every customer across all child bots.",
                reply_markup=_owner_kb(),
            )
        elif action == "bcast:perbot":
            async with sessions() as session:
                bots = (await session.scalars(
                    select(ManagedBot).where(ManagedBot.status == "active")
                )).all()
            if not bots:
                await query.message.answer("no active bots yet 😴", reply_markup=_owner_kb())
                return
            lines = ["🎯 <b>broadcast per bot</b>\n\nreply to your source message with:"]
            for b in bots:
                lines.append(f"• <code>/bcast @{b.bot_username}</code>")
            await query.message.answer("\n".join(lines), reply_markup=_owner_kb())
