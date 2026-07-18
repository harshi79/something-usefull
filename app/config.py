"""Application configuration loaded exclusively from the environment."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Settings:
    engine_bot_token: str
    database_url: str
    owner_id: int
    port: int = 8080


def _convert_database_url_for_asyncpg(url: str) -> str:
    """Convert a PostgreSQL URL to use asyncpg driver and translate sslmode to ssl."""
    parsed = urlparse(url)

    # Convert postgres:// or postgresql:// to postgresql+asyncpg://
    scheme = parsed.scheme
    if scheme == "postgres":
        scheme = "postgresql+asyncpg"
    elif scheme == "postgresql":
        scheme = "postgresql+asyncpg"

    # Parse query parameters and convert sslmode to ssl for asyncpg
    query_params = parse_qs(parsed.query, keep_blank_values=True)
    if "sslmode" in query_params:
        sslmode = query_params.pop("sslmode")[0]
        # Map libpq sslmode values to asyncpg ssl parameter
        # asyncpg: ssl=False (disable), ssl=True (require/verify-ca/verify-full)
        if sslmode == "disable":
            query_params["ssl"] = ["false"]
        else:  # require, verify-ca, verify-full, prefer, allow
            query_params["ssl"] = ["true"]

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
    # Convert URL for asyncpg driver and handle sslmode -> ssl translation
    database_url = _convert_database_url_for_asyncpg(database_url)
    return Settings(os.environ["ENGINE_BOT_TOKEN"], database_url, owner_id, port)
