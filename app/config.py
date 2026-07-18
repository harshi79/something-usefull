"""Application configuration loaded exclusively from the environment."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

log = logging.getLogger(__name__)

# Branding video shown by the ENGINE bot's /start only. Child bots never see
# this — their owners attach their own link from the bot settings instead.
DEFAULT_ENGINE_VIDEO_URL = "https://imglink.cc/cdn/3flV2NYnqy.mp4"


@dataclass(frozen=True, slots=True)
class Settings:
    engine_bot_token: str
    database_url: str
    owner_id: int
    port: int = 8080
    engine_video_url: str = DEFAULT_ENGINE_VIDEO_URL


def _convert_database_url_for_psycopg(url: str) -> str:
    """Convert a PostgreSQL URL to use the psycopg async driver.

    psycopg (psycopg3) is SQLAlchemy's recommended async PostgreSQL driver
    and natively supports all libpq connection parameters (sslmode, etc.),
    avoiding the ``channel_binding`` incompatibility that exists between
    newer SQLAlchemy versions and asyncpg.
    """
    parsed = urlparse(url)

    # Convert postgres://, postgresql://, or postgresql+asyncpg://
    # to postgresql+psycopg:// (async via SQLAlchemy create_async_engine).
    scheme = parsed.scheme
    if scheme in {"postgres", "postgresql", "postgresql+asyncpg"}:
        scheme = "postgresql+psycopg"

    # Parse query parameters and normalise SSL settings for psycopg.
    # psycopg uses the standard libpq sslmode parameter, so we convert
    # asyncpg's non-standard ``ssl`` back to ``sslmode`` when present.
    query_params = parse_qs(parsed.query, keep_blank_values=True)

    if "ssl" in query_params and "sslmode" not in query_params:
        ssl_val = query_params.pop("ssl")[0].lower()
        if ssl_val in {"false", "0", "no"}:
            query_params["sslmode"] = ["disable"]
        else:
            query_params["sslmode"] = ["require"]

    # Reconstruct query string
    new_query = urlencode(query_params, doseq=True)

    # Rebuild URL with new scheme and query
    return urlunparse((scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment))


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
    # Convert URL for psycopg driver
    database_url = _convert_database_url_for_psycopg(database_url)
    # Unset → default branding video; explicitly empty → text-only home screen.
    engine_video_url = os.getenv("ENGINE_VIDEO_URL")
    engine_video_url = DEFAULT_ENGINE_VIDEO_URL if engine_video_url is None else engine_video_url.strip()
    return Settings(os.environ["ENGINE_BOT_TOKEN"], database_url, owner_id, port, engine_video_url)
