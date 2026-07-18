"""Buffer media_group messages so albums relay as one Telegram album.

When a customer sends multiple photos/videos in a media group, Telegram
delivers them as separate updates with the same ``media_group_id`` and a short
spread (< 2 seconds). We hold them briefly and release the group when either
(a) the next message in the chat has a different media_group_id, or (b) a
timeout fires — whichever comes first.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

from aiogram.types import Message

log = logging.getLogger(__name__)

AlbumKey = tuple[int, int, str]  # (bot_id, user_id, media_group_id)
Release = Callable[[list[Message]], Awaitable[None]]


class AlbumBuffer:
    def __init__(self, delay: float = 1.2) -> None:
        self.delay = delay
        self._buf: dict[AlbumKey, list[Message]] = {}
        self._timers: dict[AlbumKey, asyncio.Task[None]] = {}

    async def add(self, key: AlbumKey, message: Message, release: Release) -> bool:
        """Return True if caller should NOT forward this message itself (buffer owns it)."""
        mg = message.media_group_id
        if not mg:
            return False
        self._buf.setdefault(key, []).append(message)
        # Cancel the previous flush timer — we got another piece of the album.
        old = self._timers.pop(key, None)
        if old:
            old.cancel()
        self._timers[key] = asyncio.create_task(self._flush_after(key, release))
        return True

    async def _flush_after(self, key: AlbumKey, release: Release) -> None:
        await asyncio.sleep(self.delay)
        messages = self._buf.pop(key, [])
        self._timers.pop(key, None)
        if not messages:
            return
        # Keep Telegram's send_media_group order (message_id order).
        messages.sort(key=lambda m: m.message_id)
        try:
            await release(messages)
        except Exception:
            log.exception("Album flush failed key=%s", key)

    def drop(self, key: AlbumKey) -> None:
        self._buf.pop(key, None)
        task = self._timers.pop(key, None)
        if task:
            task.cancel()

    async def close(self) -> None:
        for t in list(self._timers.values()):
            t.cancel()
        self._buf.clear()
        self._timers.clear()
