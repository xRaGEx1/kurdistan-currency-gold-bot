"""Handlers for displaying live currency, city markets, and gold prices with inline filter tabs."""

from __future__ import annotations

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from bot.db.repository import DatabaseRepository
from bot.utils.keyboards import prices_inline_keyboard
from bot.utils.text import format_prices_message

VALID_PRICE_TABS = ("cities", "major", "all_currencies", "gold", "all")


async def show_live_prices_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Display live prices board when user taps '📊 نرخی ئێستا' or /prices."""
    user = update.effective_user
    repo: DatabaseRepository = context.application.bot_data["repo"]

    if user is not None:
        await repo.upsert_user(
            user_id=user.id,
            username=user.username,
            first_name=user.first_name,
        )

    prices_dict = await repo.get_all_prices()
    text = format_prices_message(prices_dict, filter_category="major")

    if update.message:
        await update.message.reply_text(
            text,
            parse_mode="HTML",
            reply_markup=prices_inline_keyboard(active_tab="major"),
        )


async def prices_callback_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle inline tab switching (cities / major / all_currencies / gold) and manual refresh."""
    query = update.callback_query
    if query is None or not query.data:
        return

    repo: DatabaseRepository = context.application.bot_data["repo"]
    parts = query.data.split(":")
    action = parts[1] if len(parts) > 1 else "major"

    is_refresh = action == "refresh"
    if is_refresh:
        active_tab = parts[2] if len(parts) > 2 else "major"
    else:
        active_tab = "major" if action == "currency" else action

    if active_tab not in VALID_PRICE_TABS:
        active_tab = "major"

    prices_dict = await repo.get_all_prices()
    new_text = format_prices_message(prices_dict, filter_category=active_tab)
    new_markup = prices_inline_keyboard(active_tab=active_tab)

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
        await query.answer("✅ نرخەکان نوێکرانەوە")
    else:
        await query.answer()
