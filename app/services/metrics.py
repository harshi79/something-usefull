"""Prometheus metrics exposed on the health HTTP server."""
from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST
from aiohttp import web


RELAYED = Counter("yorigram_messages_relayed_total", "Customer→owner messages relayed", ["bot_id"])
REPLIED = Counter("yorigram_messages_replied_total", "Owner→customer replies delivered", ["bot_id"])
BLOCKED = Counter("yorigram_messages_blocked_total", "Messages dropped because user is blocked", ["bot_id"])
RATE_LIMITED = Counter("yorigram_messages_rate_limited_total", "Messages dropped by anti-spam", ["bot_id"])
CHILD_BOTS = Gauge("yorigram_child_bots_active", "Number of child bots currently polling")
BROADCASTS = Counter("yorigram_broadcasts_total", "Owner broadcasts run")
RELAY_LATENCY = Histogram(
    "yorigram_relay_latency_seconds", "Time from receiving customer msg to forwarding it",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)


async def metrics(_: web.Request) -> web.Response:
    return web.Response(body=generate_latest(), content_type=CONTENT_TYPE_LATEST)


def register_metrics(app: web.Application) -> None:
    app.router.add_get("/metrics", metrics)
