from __future__ import annotations

from aiogram.types import Message


def forwarded_chat(message: Message) -> tuple[int, str] | None:
    """Return the original group/channel ID and display title from a forwarded update."""
    origin = message.forward_origin
    chat = getattr(origin, "chat", None) if origin else None
    if chat is None:  # compatibility with older Bot API update fields
        chat = getattr(message, "forward_from_chat", None)
    if chat is None or chat.type not in {"group", "supergroup", "channel"}:
        return None
    return chat.id, (chat.title or "this group/channel")
