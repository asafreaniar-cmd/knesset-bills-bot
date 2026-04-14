"""
main.py — Entry point for the Knesset Bills Bot.

Startup sequence:
  1. Initialise logging.
  2. Initialise the database schema.
  3. Fetch new bills from the official Knesset OData API
     (only new bills — already-indexed ones are skipped).
  4. Run the Telegram bot via long-polling.

Run with:
    python main.py [--no-fetch] [--force-reindex]
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from aiohttp import web

from utils.logging_utils import setup_logging

setup_logging()
logger = logging.getLogger(__name__)


async def _start_health_server() -> None:
    """Health server on port 7860 — required for HuggingFace Spaces."""
    async def _ok(request):
        return web.Response(text="OK")
    app = web.Application()
    app.router.add_get("/", _ok)
    app.router.add_get("/health", _ok)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 7860).start()
    logger.info("Health server running on port 7860")


async def _run_bot() -> None:
    from bot.bot import create_application
    app = create_application()

    logger.info("Starting Telegram bot (long-polling)…")
    async with app:
        await app.start()
        await app.updater.start_polling(
            allowed_updates=["message"],
            drop_pending_updates=True,
        )
        logger.info("Bot is running. Press Ctrl+C to stop.")
        try:
            await asyncio.sleep(float("inf"))
        except (asyncio.CancelledError, KeyboardInterrupt):
            pass
        finally:
            logger.info("Shutting down…")
            await app.updater.stop()
            await app.stop()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Knesset Bills Telegram Bot")
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="Skip fetching from the Knesset API on startup (use existing DB)",
    )
    parser.add_argument(
        "--force-reindex",
        action="store_true",
        help="Re-index all bills even if already in the database",
    )
    args = parser.parse_args()

    # --- Database init ---
    import config
    from index.database import init_db
    logger.info(f"Initialising database at {config.DB_PATH}…")
    init_db()

    # --- Fetch + index ---
    from index.database import count_bills as _count
    already_indexed = _count()
    if not args.no_fetch and (args.force_reindex or already_indexed == 0):
        logger.info(
            f"Fetching bills for {config.MK_NAME} "
            f"(Knesset {config.TARGET_KNESSET}) from OData API…"
        )
        try:
            records = await asyncio.to_thread(
                __import__("fetch.fetch_bills", fromlist=["fetch_mk_bills"]).fetch_mk_bills
            )
            if records:
                from index.indexer import index_all
                await asyncio.to_thread(index_all, records, args.force_reindex)
            else:
                logger.warning("No records fetched. Continuing with existing database.")
        except Exception as exc:
            logger.error(f"Fetch/index error (continuing with existing DB): {exc}")
    else:
        logger.info(f"Database already has {already_indexed} bills — skipping fetch.")

    from index.database import count_bills
    logger.info(f"Database ready — {count_bills()} bills indexed.")

    # --- Health server (HuggingFace Spaces requires port 7860) ---
    await _start_health_server()

    # --- Start bot ---
    await _run_bot()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Stopped by user.")
        sys.exit(0)
