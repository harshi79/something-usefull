"""Application configuration loaded exclusively from the environment."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Settings:
    engine_bot_token: str
    database_url: str
    owner_id: int
    port: int = 8080


def load_settings() -> Settings:
    missing = [key for key in ("ENGINE_BOT_TOKEN", "DATABASE_URL", "OWNER_ID") if not os.getenv(key)]
    if missing:
        message = f"Missing required environment variable(s): {', '.join(missing)}"
        log.error(message)
        raise RuntimeError(message)
    try:
        owner_id = int(os.environ["OWNER_ID"])
        port = int(os.getenv("PORT", "8080"))
    except ValueError as exc:
        raise RuntimeError("OWNER_ID and PORT must be integers") from exc
    database_url = os.environ["DATABASE_URL"]
    # Neon URLs are often supplied as postgres://; SQLAlchemy async needs this driver.
    if database_url.startswith("postgres://"):
        database_url = "postgresql+asyncpg://" + database_url.removeprefix("postgres://")
    elif database_url.startswith("postgresql://"):
        database_url = "postgresql+asyncpg://" + database_url.removeprefix("postgresql://")
    return Settings(os.environ["ENGINE_BOT_TOKEN"], database_url, owner_id, port)
