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
    redis_url: str | None = None
    # Per-user anti-spam on child bots: max messages within the window.
    rate_limit_per_minute: int = 20
    # Broadcast throttling sleep between sends (seconds).
    broadcast_sleep: float = 0.08


def _convert_database_url_for_psycopg(url: str) -> str:
    """Convert a PostgreSQL URL to use the psycopg async driver."""
    parsed = urlparse(url)
    scheme = parsed.scheme
    if scheme in {"postgres", "postgresql", "postgresql+asyncpg"}:
        scheme = "postgresql+psycopg"
    query_params = parse_qs(parsed.query, keep_blank_values=True)
    if "ssl" in query_params and "sslmode" not in query_params:
        ssl_val = query_params.pop("ssl")[0].lower()
        query_params["sslmode"] = ["disable"] if ssl_val in {"false", "0", "no"} else ["require"]
    new_query = urlencode(query_params, doseq=True)
    return urlunparse((scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment))


def load_settings() -> Settings:
    missing = [k for k in ("ENGINE_BOT_TOKEN", "DATABASE_URL", "OWNER_ID") if not os.getenv(k)]
    if missing:
        message = f"Missing required environment variable(s): {', '.join(missing)}"
        log.error(message)
        raise RuntimeError(message)
    try:
        owner_id = int(os.environ["OWNER_ID"])
        port = int(os.getenv("PORT", "8080"))
        rate_limit = int(os.getenv("RATE_LIMIT_PER_MINUTE", "20"))
        bcast_sleep = float(os.getenv("BROADCAST_SLEEP", "0.08"))
    except ValueError as exc:
        raise RuntimeError("OWNER_ID, PORT, RATE_LIMIT_PER_MINUTE and BROADCAST_SLEEP must be numeric") from exc
    database_url = _convert_database_url_for_psycopg(os.environ["DATABASE_URL"])
    engine_video_url = os.getenv("ENGINE_VIDEO_URL")
    engine_video_url = DEFAULT_ENGINE_VIDEO_URL if engine_video_url is None else engine_video_url.strip()
    redis_url = os.getenv("REDIS_URL")
    if redis_url:
        redis_url = redis_url.strip() or None
    return Settings(
        engine_bot_token=os.environ["ENGINE_BOT_TOKEN"],
        database_url=database_url,
        owner_id=owner_id,
        port=port,
        engine_video_url=engine_video_url,
        redis_url=redis_url,
        rate_limit_per_minute=rate_limit,
        broadcast_sleep=bcast_sleep,
    )
