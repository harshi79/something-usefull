from __future__ import annotations

import html

from aiogram.types import User

DEFAULT_START_TEMPLATES = {
    "en": (
        "yo {first_name} 👋 what's good?\n\n"
        "you've reached the official line — drop your message below and it goes straight to the team ⚡\n\n"
        "we usually reply fast, so don't be shy 🙌"
    ),
    "hi": (
        "नमस्ते {first_name} 👋 क्या हाल है?\n\n"
        "ये official लाइन है — नीचे अपना message लिखो, सीधे टीम तक पहुंचेगा ⚡\n\n"
        "हम जल्दी reply करते हैं, बेझिझक लिखो 🙌"
    ),
}

DEFAULT_WELCOME_TEMPLATES = {
    "en": (
        "got it! your message is with the team now ✨ "
        "we'll hit you back here as soon as we can — just keep this chat open 🙌"
    ),
    "hi": (
        "मिल गया! आपका message टीम तक पहुंच गया है ✨ "
        "हम जल्दी ही यहीं reply करेंगे — बस ये chat खुला रखें 🙌"
    ),
}


class _SafeValues(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _values(user: User) -> dict[str, str]:
    return _SafeValues(
        mention=user.mention_html(),
        id=str(user.id),
        username=html.escape(f"@{user.username}" if user.username else ""),
        first_name=html.escape(user.first_name),
    )


def _render(template: str, user: User) -> str:
    return html.escape(template).format_map(_values(user))


def render_start(template: str | None, language: str, user: User) -> str:
    text = template or DEFAULT_START_TEMPLATES.get(language, DEFAULT_START_TEMPLATES["en"])
    return _render(text, user)


WELCOME_DISABLED = "__off__"


def render_welcome(template: str | None, language: str, user: User) -> str:
    """Render the after-first-message welcome.

    ``None``  → use the default template for the language.
    ``WELCOME_DISABLED`` (the string "__off__") → caller should NOT send any welcome.
    any other non-empty string → custom template.
    """
    if template == WELCOME_DISABLED:
        return ""
    text = template or DEFAULT_WELCOME_TEMPLATES.get(language, DEFAULT_WELCOME_TEMPLATES["en"])
    return _render(text, user)


def welcome_enabled(template: str | None) -> bool:
    return template != WELCOME_DISABLED
