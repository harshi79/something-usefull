from __future__ import annotations

import html

from aiogram.types import User

DEFAULT_START_TEMPLATES = {
    "en": "Hi {first_name}! 👋\nThis bot sends your message directly to me.\nType anything and I’ll reply as soon as I can.",
    "hi": "नमस्ते {first_name}! 👋\nयह बॉट आपका संदेश सीधे मुझ तक भेजता है।\nकुछ भी लिखें, मैं जल्द जवाब दूँगा।",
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
