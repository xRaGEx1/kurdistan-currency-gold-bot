"""Guided Calculator ConversationHandler and Smart Quick-Input chat parser."""

from __future__ import annotations

from telegram import Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from bot.config import ASSETS
from bot.db.repository import DatabaseRepository
from bot.services.calculator import (
    convert_currency,
    convert_gold,
    parse_and_calculate,
)
from bot.utils.keyboards import (
    BTN_QUICK_CALC,
    MAIN_MENU_BUTTONS,
    calc_asset_selection_keyboard,
    calc_cancel_keyboard,
    calc_unit_keyboard,
    main_menu_keyboard,
)
from bot.utils.text import format_price, parse_positive_number

# Guided Calculator states
SELECT_CALC_ASSET = 10
SELECT_CALC_MODE = 11
ENTER_CALC_AMOUNT = 12


async def start_calc_flow(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Entry point for Guided Calculator mode ('🧮 حاسیبەی خێرا' or /calc)."""
    user = update.effective_user
    repo: DatabaseRepository = context.application.bot_data["repo"]
    if user is not None:
        await repo.upsert_user(user.id, user.username, user.first_name)

    text = (
        "🧮 <b>حاسیبەی خێرای دراو و زێڕ (هەنگاوی ١ لە ٣)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "تکایە جۆری دراو یان عەیارەی زێڕ هەڵبژێرە لە خوارەوە:\n\n"
        "💡 <i>تێبینی: هەر کاتێکیش بتەوێت، دەتوانیت ڕاستەوخۆ لە چاتدا بڕەکە بنووسیت وەک:</i>\n"
        "• <code>٣٠٠ دۆلار</code> یان <code>250 usd</code>\n"
        "• <code>١٥٠٠٠٠ دینار</code> یان <code>٢ وەرەقە</code>\n"
        "• <code>٥ مسقاڵ ٢١</code> یان <code>2.5 21k</code>"
    )
    markup = calc_asset_selection_keyboard()

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(
            text, parse_mode="HTML", reply_markup=markup
        )
    elif update.message:
        await update.message.reply_text(
            text, parse_mode="HTML", reply_markup=markup
        )

    return SELECT_CALC_ASSET


async def switch_calc_asset_page_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Toggle between major currencies/gold ('main') and all other currencies ('more')."""
    query = update.callback_query
    if query is None or not query.data:
        return SELECT_CALC_ASSET
    page = query.data.split(":", 1)[1]
    await query.answer()
    await query.edit_message_reply_markup(
        reply_markup=calc_asset_selection_keyboard(page=page)
    )
    return SELECT_CALC_ASSET


async def select_calc_asset_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Step 2: Store chosen asset and ask user for unit/conversion direction."""
    query = update.callback_query
    if query is None or not query.data:
        return ConversationHandler.END

    asset_code = query.data.split(":", 1)[1].upper()
    if asset_code not in ASSETS:
        await query.answer("❌ ئەم جۆرە نەدۆزرایەوە.", show_alert=True)
        return ConversationHandler.END

    repo: DatabaseRepository = context.application.bot_data["repo"]
    meta = ASSETS[asset_code]
    price_rec = await repo.get_price(asset_code)
    current_price = price_rec.price if price_rec else meta.seed_price

    context.user_data["calc_asset_code"] = asset_code

    text = (
        "🧮 <b>حاسیبەی خێرا (هەنگاوی ٢ لە ٣)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 <b>جۆری هەڵبژێردراو:</b> {meta.name_ku}\n"
        f"📊 <b>نرخی ئێستا:</b> <code>{format_price(current_price, meta.unit_currency)}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "تکایە شێوازی هەژمارکردن هەڵبژێرە:"
    )
    await query.answer()
    await query.edit_message_text(
        text, parse_mode="HTML", reply_markup=calc_unit_keyboard(asset_code)
    )
    return SELECT_CALC_MODE


async def select_calc_mode_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Step 3: Store conversion mode/unit and ask user to enter the amount."""
    query = update.callback_query
    if query is None or not query.data:
        return ConversationHandler.END

    mode = query.data.split(":", 1)[1]
    asset_code = context.user_data.get("calc_asset_code", "USD_100")
    meta = ASSETS.get(asset_code, ASSETS["USD_100"])
    context.user_data["calc_mode"] = mode

    if mode == "iqd_to_foreign":
        prompt_unit = "بڕی دیناری عێراقی (بۆ نمونە: <code>250000</code>)"
    elif mode == "foreign_to_iqd":
        prompt_unit = f"بڕی {meta.unit_label_ku} (بۆ نمونە: <code>250</code>)"
    elif mode == "mithqal":
        prompt_unit = "ژمارەی مسقاڵ (بۆ نمونە: <code>3.5</code> یان <code>٥</code>)"
    elif mode == "gram":
        prompt_unit = "کێش بە گرام (بۆ نمونە: <code>12.5</code> یان <code>١٠</code>)"
    else:
        prompt_unit = "ژمارەی ئۆنسە (بۆ نمونە: <code>1.5</code>)"

    text = (
        "🧮 <b>حاسیبەی خێرا (هەنگاوی ٣ لە ٣)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 <b>جۆر:</b> {meta.name_ku}\n"
        f"✍️ تکایە {prompt_unit} بنووسە:"
    )

    await query.answer()
    await query.edit_message_text(
        text, parse_mode="HTML", reply_markup=calc_cancel_keyboard()
    )
    return ENTER_CALC_AMOUNT


async def receive_calc_amount(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Step 4: Parse amount and return instant conversion in IQD and USD."""
    if update.message is None or not update.message.text:
        return ENTER_CALC_AMOUNT

    raw_text = update.message.text.strip()
    if raw_text in MAIN_MENU_BUTTONS:
        context.user_data.pop("calc_asset_code", None)
        context.user_data.pop("calc_mode", None)
        await update.message.reply_text(
            "ℹ️ حاسیبەی هەنگاو بە هەنگاو داخرا.",
            reply_markup=main_menu_keyboard(),
        )
        return ConversationHandler.END

    amount = parse_positive_number(raw_text)
    if amount is None:
        await update.message.reply_text(
            "⚠️ <b>ژمارەکە نادروستە!</b>\n"
            "تکایە تەنها ژمارەیەکی دروست بنووسە (بۆ نمونە: <code>250</code> یان <code>٢.٥</code>):",
            parse_mode="HTML",
            reply_markup=calc_cancel_keyboard(),
        )
        return ENTER_CALC_AMOUNT

    repo: DatabaseRepository = context.application.bot_data["repo"]
    prices_map = await repo.get_prices_map()

    asset_code = context.user_data.get("calc_asset_code", "USD_100")
    mode = context.user_data.get("calc_mode", "foreign_to_iqd")
    meta = ASSETS.get(asset_code, ASSETS["USD_100"])

    if meta.category == "currency":
        result = convert_currency(
            asset_code=asset_code,
            amount=amount,
            mode=mode,
            prices=prices_map,
        )
    else:
        result = convert_gold(
            asset_code=asset_code,
            amount=amount,
            unit=mode,
            prices=prices_map,
        )

    context.user_data.pop("calc_asset_code", None)
    context.user_data.pop("calc_mode", None)

    await update.message.reply_text(
        result.format_message_ku(),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )
    return ConversationHandler.END


async def cancel_calc_flow(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Cancel the guided calculator conversation."""
    context.user_data.pop("calc_asset_code", None)
    context.user_data.pop("calc_mode", None)

    cancel_msg = "❌ حاسیبەی خێرا داخرا."
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(cancel_msg)
    elif update.message:
        await update.message.reply_text(
            cancel_msg, reply_markup=main_menu_keyboard()
        )
    return ConversationHandler.END


async def smart_quick_calc_message_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Fallback message handler for Smart Quick-Input mode outside menus.
    Automatically parses inputs like '250 usd', '150000 iqd', '٣٠٠ دۆلار', '2.5 21k', '٥ مسقاڵ ٢١'.
    """
    if update.message is None or not update.message.text:
        return

    user = update.effective_user
    repo: DatabaseRepository = context.application.bot_data["repo"]
    if user is not None:
        await repo.upsert_user(user.id, user.username, user.first_name)

    prices_map = await repo.get_prices_map()
    result = parse_and_calculate(update.message.text, prices=prices_map)

    if result is not None:
        await update.message.reply_text(
            result.format_message_ku(),
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        return

    # Friendly Sorani Kurdish guidance if free text wasn't recognized
    await update.message.reply_text(
        "💡 <b>تێگەیشتن لە داواکارییەکەت نەکرا!</b>\n\n"
        "دەتوانیت دوگمەکانی مێنوی خوارەوە بەکاربهێنیت، یان بۆ <b>حاسیبەی خێرا</b> بەم شێوەیە بنووسیت:\n"
        "• <code>٣٠٠ دۆلار</code> یان <code>250 usd</code>\n"
        "• <code>٢ وەرەقە</code> یان <code>150000 دینار</code>\n"
        "• <code>٥ مسقاڵ ٢١</code> یان <code>2.5 21k</code>\n"
        "• <code>١٠ گرام ١٨</code> یان <code>100 یۆرۆ</code>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


def build_calc_conversation_handler() -> ConversationHandler:
    """Build the ConversationHandler for Guided Calculator mode."""
    return ConversationHandler(
        entry_points=[
            MessageHandler(
                filters.Regex(f"^{BTN_QUICK_CALC}$"), start_calc_flow
            ),
            CommandHandler("calc", start_calc_flow),
        ],
        states={
            SELECT_CALC_ASSET: [
                CallbackQueryHandler(
                    switch_calc_asset_page_callback,
                    pattern=r"^calc_page:(main|more)$",
                ),
                CallbackQueryHandler(
                    select_calc_asset_callback, pattern=r"^calc_asset:.+$"
                ),
            ],
            SELECT_CALC_MODE: [
                CallbackQueryHandler(
                    select_calc_mode_callback, pattern=r"^calc_mode:.+$"
                ),
            ],
            ENTER_CALC_AMOUNT: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, receive_calc_amount
                ),
            ],
        },
        fallbacks=[
            CallbackQueryHandler(cancel_calc_flow, pattern=r"^calc_cancel$"),
            CommandHandler("cancel", cancel_calc_flow),
        ],
        allow_reentry=True,
    )
