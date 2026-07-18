"""Forum-topic (thread) helpers for destination supergroups."""
from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

log = logging.getLogger(__name__)

THREAD_START = (
    "📬 <b>new customer</b>\n"
    "user: {mention}\n"
    "id: <code>{uid}</code>\n"
    "first message below ⬇️"
)


async def ensure_thread(
    bot: Bot,
    chat_id: int,
    user_mention: str,
    user_id: int,
) -> int | None:
    """Create a named forum topic for this customer if we have rights."""
    try:
        forum = await bot.get_chat(chat_id)
        if forum.type != "supergroup" or not forum.is_forum:
            return None
        topic = await bot.create_forum_topic(
            chat_id=chat_id,
            name=f"💬 {user_id}",
        )
        return topic.message_thread_id
    except TelegramBadRequest as exc:
        # Common: bot lacks manage_topics, or chat isn't actually a forum.
        log.warning("Could not create forum topic in chat=%s: %s", chat_id, exc.message)
        return None
    except Exception:
        log.exception("Unexpected error creating forum topic in chat=%s", chat_id)
        return None
