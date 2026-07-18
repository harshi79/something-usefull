"""Direct video-link handling for /start videos.

Owners never upload files to us — they host the video themselves on
https://imglink.cc and paste the URL. Telegram's servers fetch the
video straight from that link when we send it by URL, as long as it is a
direct, reachable video file of at most ~20 MB.
"""
from __future__ import annotations

import logging
from urllib.parse import urlparse

import aiohttp

log = logging.getLogger(__name__)

# Telegram refuses to download remote files bigger than 20 MB.
MAX_VIDEO_BYTES = 20 * 1024 * 1024

VIDEO_EXTENSIONS = (".mp4", ".mov", ".webm", ".m4v", ".mkv")

# Only imglink.cc is allowed now — catbox.moe died.
# We accept the root domain and any subdomain (cdn.imglink.cc etc.)
TRUSTED_HOSTS = {
    "imglink.cc",
    "www.imglink.cc",
    "cdn.imglink.cc",
}


def _is_allowed_host(host: str) -> bool:
    host = host.lower()
    return host == "imglink.cc" or host.endswith(".imglink.cc")


class VideoUrlError(ValueError):
    """Raised with a machine-readable reason key when a link is rejected."""


def _is_direct(host: str, path: str) -> bool:
    if not _is_allowed_host(host):
        return False
    # imglink.cc always serves direct files; allow any path on that domain
    # (most links are /cdn/XXXX.mp4, but we don't require extension)
    return True


def normalize_video_url(raw: str) -> str:
    """Validate and normalise a user-supplied video link.

    Only https://imglink.cc/* URLs are accepted now.
    Returns the URL Telegram should fetch.  Raises :class:`VideoUrlError`
    with a reason key ("not_url" / "not_direct") the UI can map to copy.
    """
    url = raw.strip()
    if not url.lower().startswith(("http://", "https://")):
        raise VideoUrlError("not_url")
    parsed = urlparse(url)
    host = (parsed.netloc or "").lower()
    if not host or "." not in host:
        raise VideoUrlError("not_url")
    if not _is_allowed_host(host):
        raise VideoUrlError("not_direct")
    if not _is_direct(host, parsed.path):
        raise VideoUrlError("not_direct")
    return url


async def probe_video_url(url: str) -> str | None:
    """HEAD-check the link.  Returns a reason key on failure, else None.

    Best-effort: hosts that reject HEAD (405) are waved through because the
    extension/host check already did the heavy lifting.
    """
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": "YoriGramBot/1.0"}) as client:
            async with client.head(url, allow_redirects=True) as response:
                if response.status in {405, 501}:
                    return None
                if response.status >= 400:
                    return "unreachable"
                length = response.headers.get("Content-Length")
                if length and length.isdigit() and int(length) > MAX_VIDEO_BYTES:
                    return "too_big"
                content_type = (response.headers.get("Content-Type") or "").lower()
                if content_type.startswith("text/html"):
                    return "not_video"
                return None
    except (aiohttp.ClientError, TimeoutError):
        return "unreachable"
