"""
Production FastAPI Webhook & Cron Entrypoint (`main.py`) for Vercel, Render.com, and Docker.

Routes:
  - GET  /health           -> 200 OK {"status": "ok"}
  - POST /webhook/{secret} -> Validates WEBHOOK_SECRET and passes Telegram Update to PTB Application
  - GET  /cron             -> Validates ?key=<CRON_SECRET>, refreshes live market prices & triggers alerts
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import hmac
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from telegram import Update
from telegram.ext import Application

from bot.config import Settings, load_settings
from bot.db.repository import DatabaseRepository
from bot.providers.base import PriceProvider
from bot.services.alerts_service import check_and_trigger_alerts
from local_polling import (
    _refresh_live_prices,
    create_application,
    main as run_local_polling,
)

logger = logging.getLogger(__name__)


def _secrets_match(provided: str, expected: str) -> bool:
    """Constant-time comparison requiring a non-empty expected secret."""
    if not expected or not provided:
        return False
    return hmac.compare_digest(
        provided.encode("utf-8"), expected.encode("utf-8")
    )


async def _ensure_runtime_ready(
    app: FastAPI,
    register_webhook_on_startup: bool = True,
) -> tuple[Settings, Application]:
    """
    Ensure the SQLite database, PTB Application, and Telegram webhook are initialized.
    Works both inside standard ASGI lifespan (Render/Docker) and lazy serverless cold starts (Vercel).
    """
    cfg: Settings = getattr(app.state, "settings", None) or load_settings()
    app.state.settings = cfg

    active_ptb: Application | None = getattr(app.state, "ptb_app", None)
    owns_ptb = getattr(app.state, "_owns_ptb", False)

    if active_ptb is None:
        active_ptb = create_application(settings=cfg)
        app.state.ptb_app = active_ptb
        owns_ptb = True
        app.state._owns_ptb = True

    if not getattr(app.state, "_runtime_initialized", False):
        repo: DatabaseRepository = active_ptb.bot_data["repo"]
        provider: PriceProvider = active_ptb.bot_data["provider"]

        await repo.init_db()
        logger.info("SQLite database initialized at %s", cfg.database_path)

        if owns_ptb:
            try:
                updated = await _refresh_live_prices(repo, provider)
                logger.info(
                    "Startup live price hydration updated %d assets.",
                    len(updated),
                )
            except Exception as exc:
                logger.warning("Startup price hydration skipped: %s", exc)

            await active_ptb.initialize()
            await active_ptb.start()

        if (
            register_webhook_on_startup
            and cfg.webhook_base_url
            and cfg.webhook_secret
        ):
            webhook_url = (
                f"{cfg.webhook_base_url.rstrip('/')}/webhook/{cfg.webhook_secret}"
            )
            try:
                await active_ptb.bot.set_webhook(
                    url=webhook_url,
                    drop_pending_updates=True,
                )
                logger.info("Registered Telegram webhook at %s", webhook_url)
            except Exception as exc:
                logger.error("Failed to register Telegram webhook: %s", exc)

        app.state._runtime_initialized = True

    return cfg, active_ptb


def create_web_app(
    ptb_app: Application | None = None,
    settings: Settings | None = None,
    register_webhook_on_startup: bool = True,
) -> FastAPI:
    """
    Create and configure the FastAPI application wrapping the python-telegram-bot Application.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings is not None and getattr(app.state, "settings", None) is None:
            app.state.settings = settings
        if ptb_app is not None and getattr(app.state, "ptb_app", None) is None:
            app.state.ptb_app = ptb_app
            app.state._owns_ptb = False

        _, active_ptb = await _ensure_runtime_ready(
            app, register_webhook_on_startup=register_webhook_on_startup
        )
        try:
            yield
        finally:
            if getattr(app.state, "_owns_ptb", False):
                try:
                    await active_ptb.stop()
                    await active_ptb.shutdown()
                except Exception as exc:
                    logger.warning(
                        "Error shutting down PTB Application: %s", exc
                    )

    fastapi_app = FastAPI(
        title="Kurdistan Currency, Gold & Silver Bot Webhook API",
        version="1.0.0",
        lifespan=lifespan,
    )
    fastapi_app.state.settings = settings
    fastapi_app.state.ptb_app = ptb_app
    fastapi_app.state._owns_ptb = ptb_app is None
    fastapi_app.state._runtime_initialized = False

    @fastapi_app.get("/health")
    async def health_check() -> dict[str, str]:
        """Health check endpoint for Vercel, Render.com, and uptime monitors."""
        return {"status": "ok"}

    @fastapi_app.post("/webhook/{secret}")
    async def telegram_webhook(
        secret: str, request: Request
    ) -> dict[str, bool]:
        """Receive Telegram updates via webhook and dispatch to python-telegram-bot."""
        cfg, active_ptb = await _ensure_runtime_ready(
            request.app,
            register_webhook_on_startup=register_webhook_on_startup,
        )
        if not _secrets_match(secret, cfg.webhook_secret):
            raise HTTPException(
                status_code=403, detail="Invalid webhook secret"
            )

        try:
            payload: dict[str, Any] = await request.json()
        except Exception as exc:
            raise HTTPException(
                status_code=400, detail="Invalid JSON payload"
            ) from exc

        update = Update.de_json(payload, active_ptb.bot)
        if update is not None:
            await active_ptb.process_update(update)

        return {"ok": True}

    @fastapi_app.get("/cron")
    async def trigger_cron_cycle(
        request: Request,
        key: str = Query(default="", description="CRON_SECRET key"),
    ) -> dict[str, Any]:
        """
        External cron trigger endpoint (e.g. cron-job.org every 1-5 minutes):
        Validates ?key=<CRON_SECRET>, fetches latest live market prices, and checks active alerts.
        """
        cfg, active_ptb = await _ensure_runtime_ready(
            request.app,
            register_webhook_on_startup=register_webhook_on_startup,
        )
        if not _secrets_match(key, cfg.cron_secret):
            raise HTTPException(status_code=403, detail="Invalid cron key")

        repo: DatabaseRepository = active_ptb.bot_data["repo"]
        provider: PriceProvider = active_ptb.bot_data["provider"]

        updated = await _refresh_live_prices(repo, provider)
        triggered = await check_and_trigger_alerts(repo, bot=active_ptb.bot)

        return {
            "status": "ok",
            "updated_assets_count": len(updated),
            "triggered_alerts_count": len(triggered),
        }

    return fastapi_app


app = create_web_app()

if __name__ == "__main__":
    run_local_polling()
