"""Handlers for the Weekly & Monthly Gold & Silver Forecast module (🔮 پێشبینیی زێڕ و زیو)."""

from __future__ import annotations

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from bot.config import ASSETS
from bot.db.repository import DatabaseRepository
from bot.services.precious_metals_forecast import (
    PreciousMetalsForecastService,
    format_precious_metals_forecast_ku,
)
from bot.utils.keyboards import gold_forecast_inline_keyboard

VALID_FORECAST_TABS = ("gold", "silver", "news", "macro")


async def show_gold_forecast_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Display the Weekly & Monthly Gold & Silver Forecast when user taps '🔮 پێشبینیی زێڕ و زیو' or /forecast."""
    user = update.effective_user
    repo: DatabaseRepository = context.application.bot_data["repo"]
    forecast_service: PreciousMetalsForecastService = (
        context.application.bot_data["forecast_service"]
    )

    if user is not None:
        await repo.upsert_user(
            user_id=user.id,
            username=user.username,
            first_name=user.first_name,
        )

    prices_map = await repo.get_prices_map()
    usd_100 = prices_map.get("USD_100", ASSETS["USD_100"].seed_price)
    xau_oz = prices_map.get("XAU_OZ", ASSETS["XAU_OZ"].seed_price)
    xag_oz = prices_map.get("XAG_OZ", ASSETS["XAG_OZ"].seed_price)

    report = await forecast_service.get_forecast_report(
        usd_100_iqd=usd_100,
        current_xau_oz=xau_oz,
        current_xag_oz=xag_oz,
    )
    text = format_precious_metals_forecast_ku(report, tab="gold")

    if update.message:
        await update.message.reply_text(
            text,
            parse_mode="HTML",
            reply_markup=gold_forecast_inline_keyboard(active_tab="gold"),
        )


async def gold_forecast_callback_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle inline tab switching (gold / silver / news / macro / refresh) for Gold & Silver Forecast."""
    query = update.callback_query
    if query is None or not query.data:
        return

    repo: DatabaseRepository = context.application.bot_data["repo"]
    forecast_service: PreciousMetalsForecastService = (
        context.application.bot_data["forecast_service"]
    )

    parts = query.data.split(":")
    action = parts[1] if len(parts) > 1 else "gold"
    is_refresh = action == "refresh"
    if is_refresh:
        active_tab = parts[2] if len(parts) > 2 else "gold"
    else:
        active_tab = action

    # Map legacy tab names smoothly
    if active_tab in ("24h", "7d"):
        active_tab = "gold"
    elif active_tab == "ta":
        active_tab = "macro"
    elif active_tab not in VALID_FORECAST_TABS:
        active_tab = "gold"

    prices_map = await repo.get_prices_map()
    usd_100 = prices_map.get("USD_100", ASSETS["USD_100"].seed_price)
    xau_oz = prices_map.get("XAU_OZ", ASSETS["XAU_OZ"].seed_price)
    xag_oz = prices_map.get("XAG_OZ", ASSETS["XAG_OZ"].seed_price)

    report = await forecast_service.get_forecast_report(
        usd_100_iqd=usd_100,
        current_xau_oz=xau_oz,
        current_xag_oz=xag_oz,
        force_refresh=is_refresh,
    )
    new_text = format_precious_metals_forecast_ku(report, tab=active_tab)
    new_markup = gold_forecast_inline_keyboard(active_tab=active_tab)

    try:
        await query.edit_message_text(
            text=new_text,
            parse_mode="HTML",
            reply_markup=new_markup,
        )
    except BadRequest as exc:
        if "Message is not modified" not in str(exc):
            raise

    if is_refresh:
        await query.answer("✅ پێشبینیی زێڕ و زیو نوێکرایەوە")
    else:
        await query.answer()
