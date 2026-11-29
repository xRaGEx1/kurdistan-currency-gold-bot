"""Local long-polling entrypoint for the Kurdistan Region / Iraq Currency, Gold & Silver Telegram Bot."""

from __future__ import annotations

import logging
import sys

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from bot.config import Settings, load_settings
from bot.db.repository import DatabaseRepository
from bot.handlers.admin import (
    broadcast_command,
    setprice_command,
    stats_command,
    updateall_command,
)
from bot.handlers.alerts import (
    build_alert_conversation_handler,
    delete_alert_callback,
    my_alerts_handler,
    recreate_alert_callback,
)
from bot.handlers.calculator import (
    build_calc_conversation_handler,
    smart_quick_calc_message_handler,
)
from bot.handlers.forecast import (
    gold_forecast_callback_handler,
    show_gold_forecast_handler,
)
from bot.handlers.prices import (
    prices_callback_handler,
    show_live_prices_handler,
)
from bot.handlers.start import start_command
from bot.providers.base import PriceProvider
from bot.providers.iraq_market_provider import IraqMarketPriceProvider
from bot.providers.market_provider import CompositePriceProvider
from bot.services.alerts_service import check_and_trigger_alerts
from bot.services.precious_metals_forecast import PreciousMetalsForecastService
from bot.utils.keyboards import (
    BTN_GOLD_FORECAST,
    BTN_LEGACY_GOLD_FORECAST,
    BTN_LIVE_PRICES,
    BTN_MY_ALERTS,
)

logging.basicConfig(
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


async def _refresh_live_prices(
    repo: DatabaseRepository, provider: PriceProvider
) -> dict[str, float]:
    """Fetch live parallel-market prices and persist non-admin-pinned rates to SQLite."""
    current_records = await repo.get_all_prices()
    current_map = {code: rec.price for code, rec in current_records.items()}
    fetched = await provider.fetch_prices(current_map)

    updates_to_save: dict[str, float] = {}
    for code, new_val in fetched.items():
        existing_rec = current_records.get(code)
        if existing_rec and existing_rec.source == "admin":
            continue
        updates_to_save[code] = new_val

    if updates_to_save:
        await repo.update_prices_bulk(updates_to_save, source="api")
    return updates_to_save


async def background_price_and_alert_job(
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """
    Periodic JobQueue callback (runs every CHECK_INTERVAL_SECONDS, default 60s):
      1. Fetches latest Kurdistan & Iraq parallel market prices (including Gold & Silver).
      2. Updates non-admin-pinned prices in SQLite.
      3. Evaluates all active alerts and sends Sorani Kurdish notifications.
    """
    repo: DatabaseRepository = context.application.bot_data["repo"]
    provider: PriceProvider = context.application.bot_data["provider"]

    try:
        await _refresh_live_prices(repo, provider)
        triggered = await check_and_trigger_alerts(repo, bot=context.bot)
        if triggered:
            logger.info(
                "Background job triggered %d price alert(s).", len(triggered)
            )
    except Exception as exc:
        logger.exception("Error in background_price_and_alert_job: %s", exc)


async def post_init(application: Application) -> None:
    """Initialize SQLite schema, hydrate live market prices immediately, and schedule JobQueue."""
    repo: DatabaseRepository = application.bot_data["repo"]
    provider: PriceProvider = application.bot_data["provider"]
    settings: Settings = application.bot_data["settings"]

    await repo.init_db()
    logger.info("SQLite database initialized at %s", settings.database_path)

    # Immediately hydrate live parallel-market prices on startup so the first user sees real rates
    try:
        updated = await _refresh_live_prices(repo, provider)
        logger.info(
            "Initial live market hydration updated %d asset prices.",
            len(updated),
        )
    except Exception as exc:
        logger.warning("Initial live price hydration skipped: %s", exc)

    if application.job_queue is not None:
        application.job_queue.run_repeating(
            background_price_and_alert_job,
            interval=settings.check_interval_seconds,
            first=settings.check_interval_seconds,
            name="price_and_alert_monitor",
        )
        logger.info(
            "Scheduled background price & alert check every %d seconds.",
            settings.check_interval_seconds,
        )


def create_application(
    settings: Settings | None = None,
    repo: DatabaseRepository | None = None,
    provider: PriceProvider | None = None,
    forecast_service: PreciousMetalsForecastService | None = None,
) -> Application:
    """Construct and configure the python-telegram-bot Application."""
    cfg = settings or load_settings()
    if not cfg.bot_token:
        raise RuntimeError(
            "BOT_TOKEN is missing! Copy .env.example to .env and set your Telegram BOT_TOKEN."
        )

    db_repo = repo or DatabaseRepository(cfg.database_path)
    price_provider = provider or CompositePriceProvider(
        primary=IraqMarketPriceProvider(
            gold_api_key=cfg.gold_api_key,
            local_fx_api_url=cfg.local_fx_api_url,
            local_fx_api_key=cfg.local_fx_api_key,
        )
    )
    metals_forecaster = forecast_service or PreciousMetalsForecastService(
        gemini_api_key=cfg.gemini_api_key,
        gemini_model=cfg.gemini_model,
    )

    application = (
        Application.builder()
        .token(cfg.bot_token)
        .post_init(post_init)
        .build()
    )

    application.bot_data["settings"] = cfg
    application.bot_data["repo"] = db_repo
    application.bot_data["provider"] = price_provider
    application.bot_data["forecast_service"] = metals_forecaster

    # 1. Start & Help commands
    application.add_handler(CommandHandler(["start", "help"], start_command))

    # 2. Admin commands
    application.add_handler(CommandHandler("setprice", setprice_command))
    application.add_handler(CommandHandler("updateall", updateall_command))
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(CommandHandler("broadcast", broadcast_command))

    # 3. Guided ConversationHandlers (Custom Price Alerts & Guided Calculator)
    application.add_handler(build_alert_conversation_handler())
    application.add_handler(build_calc_conversation_handler())

    # 4. Main Menu Reply Keyboard & Commands (Live Prices, Gold & Silver Forecast, My Alerts)
    application.add_handler(
        MessageHandler(
            filters.Regex(f"^{BTN_LIVE_PRICES}$"), show_live_prices_handler
        )
    )
    application.add_handler(
        CommandHandler("prices", show_live_prices_handler)
    )
    application.add_handler(
        MessageHandler(
            filters.Regex(
                f"^({BTN_GOLD_FORECAST}|{BTN_LEGACY_GOLD_FORECAST})$"
            ),
            show_gold_forecast_handler,
        )
    )
    application.add_handler(
        CommandHandler("forecast", show_gold_forecast_handler)
    )
    application.add_handler(
        MessageHandler(filters.Regex(f"^{BTN_MY_ALERTS}$"), my_alerts_handler)
    )
    application.add_handler(CommandHandler("myalerts", my_alerts_handler))

    # 5. Inline CallbackQuery handlers
    application.add_handler(
        CallbackQueryHandler(prices_callback_handler, pattern=r"^prices:")
    )
    application.add_handler(
        CallbackQueryHandler(
            gold_forecast_callback_handler, pattern=r"^forecast:"
        )
    )
    application.add_handler(
        CallbackQueryHandler(delete_alert_callback, pattern=r"^alert_del:\d+$")
    )
    application.add_handler(
        CallbackQueryHandler(
            recreate_alert_callback, pattern=r"^alert_recreate:\d+$"
        )
    )

    # 6. Smart Quick-Input Calculator fallback for any direct chat text message
    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND, smart_quick_calc_message_handler
        )
    )

    return application


def main() -> None:
    """Entrypoint to run the Telegram bot via local long polling."""
    try:
        app = create_application()
    except RuntimeError as err:
        logger.error("%s", err)
        sys.exit(1)

    logger.info("Starting Kurdistan Currency, Gold & Silver Telegram Bot (polling)...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
