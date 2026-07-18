from __future__ import annotations

import html

from aiogram.types import User

DEFAULT_START_TEMPLATES = {
    "en": ("yo {first_name} 👋 what's good?\n\n"
           "you've reached the official line — drop your message below and it goes straight to the team ⚡\n\n"
           "we usually reply fast, so don't be shy 🙌"),
    "hi": ("नमस्ते {first_name} 👋 क्या हाल है?\n\n"
           "ये official लाइन है — नीचे अपना message लिखो, सीधे टीम तक पहुंचेगा ⚡\n\n"
           "हम जल्दी reply करते हैं, बेझिझक लिखो 🙌"),
}


class _SafeValues(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def render_start(template: str | None, language: str, user: User) -> str:
    text = template or DEFAULT_START_TEMPLATES.get(language, DEFAULT_START_TEMPLATES["en"])
    # Customer text is escaped because child bots use HTML parse mode.  Insert only
    # the trusted mention markup after escaping so {mention} remains a real link.
    escaped = html.escape(text)
    values = _SafeValues(
        mention=user.mention_html(),
        id=str(user.id),
        username=html.escape(f"@{user.username}" if user.username else ""),
        first_name=html.escape(user.first_name),
    )
    return escaped.format_map(values)
