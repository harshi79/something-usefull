from __future__ import annotations

import asyncio
import logging

from app.bot_main import run_engine_bot
from app.config import load_settings
from app.db import init_db, make_engine, make_session_factory
from app.health_server import start_health_server
from app.services.bots_manager import BotsManager


async def main() -> None:
    settings = load_settings()
    engine = make_engine(settings)
    sessions = make_session_factory(engine)
    await init_db(engine)
    manager = BotsManager(sessions)
    await manager.load_active()
    health = await start_health_server(settings.port)
    logging.getLogger(__name__).info("Health server listening on port %s", settings.port)
    try:
        await run_engine_bot(settings, sessions, manager)
    finally:
        await manager.shutdown()
        await health.cleanup()
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
