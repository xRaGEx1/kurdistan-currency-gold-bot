"""Guided ConversationHandler and callbacks for Custom Price Alerts (🔔 ئاگادارکەرەوەی تایبەت)."""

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

from bot.config import ASSETS, Settings
from bot.db.repository import (
    AlertRecord,
    DatabaseRepository,
    MaxAlertsExceededError,
)
from bot.utils.keyboards import (
    BTN_CUSTOM_ALERT,
    MAIN_MENU_BUTTONS,
    alert_asset_selection_keyboard,
    alert_cancel_keyboard,
    alert_condition_keyboard,
    main_menu_keyboard,
    my_alerts_keyboard,
)
from bot.utils.text import condition_label_ku, format_price, parse_positive_number

# Conversation states
SELECT_ALERT_ASSET = 1
SELECT_ALERT_CONDITION = 2
ENTER_ALERT_TARGET = 3


def _format_user_alerts_list_ku(
    alerts: list[AlertRecord], max_alerts: int
) -> str:
    """Format the list of active alerts for a user in Sorani Kurdish."""
    if not alerts:
        return (
            "📋 <b>ئاگادارکەرەوە چالاکەکانت (٠ لە "
            f"{max_alerts})</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "لە ئێستادا هیچ ئاگادارکەرەوەیەکی چالاکت نییە.\n\n"
            "💡 بۆ دانانی ئاگادارکەرەوەی نوێ، کلیک لە دوگمەی خوارەوە بکە:"
        )

    lines = [
        f"📋 <b>ئاگادارکەرەوە چالاکەکانت ({len(alerts)} لە {max_alerts})</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for idx, alert in enumerate(alerts, start=1):
        meta = ASSETS.get(alert.asset_code)
        name_ku = meta.name_ku if meta else alert.asset_code
        unit_curr = meta.unit_currency if meta else "IQD"
        cond_ku = condition_label_ku(alert.condition)
        target_str = format_price(alert.target_price, unit_curr)
        lines.append(
            f"<b>{idx}. {name_ku}</b>\n"
            f"   • مەرج: {cond_ku}\n"
            f"   • نرخی ئامانج: <code>{target_str}</code>"
        )

    lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━━━",
            "🗑 بۆ سڕینەوەی هەر کامێکیان، کلیک لە دوگمەی تایبەت بە خۆی بکە:",
        ]
    )
    return "\n".join(lines)


async def my_alerts_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Display the user's active alerts with one-click delete buttons."""
    user = update.effective_user
    if user is None:
        return
    repo: DatabaseRepository = context.application.bot_data["repo"]
    settings: Settings = context.application.bot_data["settings"]

    await repo.upsert_user(user.id, user.username, user.first_name)
    alerts = await repo.get_user_active_alerts(user.id)
    text = _format_user_alerts_list_ku(alerts, settings.max_alerts_per_user)
    markup = my_alerts_keyboard(alerts)

    if update.message:
        await update.message.reply_text(
            text, parse_mode="HTML", reply_markup=markup
        )
    elif update.callback_query:
        await update.callback_query.edit_message_text(
            text, parse_mode="HTML", reply_markup=markup
        )
        await update.callback_query.answer()


async def start_alert_flow(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Step 1: Check max alerts limit and ask user to pick an asset."""
    user = update.effective_user
    if user is None:
        return ConversationHandler.END

    repo: DatabaseRepository = context.application.bot_data["repo"]
    settings: Settings = context.application.bot_data["settings"]

    await repo.upsert_user(user.id, user.username, user.first_name)
    active_alerts = await repo.get_user_active_alerts(user.id)

    if len(active_alerts) >= settings.max_alerts_per_user:
        limit_msg = (
            f"⚠️ <b>ببورە، تۆ گەیشتوویتە زۆرترین ژمارەی ڕێگەپێدراو ({settings.max_alerts_per_user} ئاگادارکەرەوەی چالاک).</b>\n\n"
            "تکایە سەرەتا یەکێک لە ئاگادارکەرەوە کۆنەکانت بسڕەوە بۆ ئەوەی بتوانیت دانەیەکی نوێ زیاد بکەیت:\n\n"
            + _format_user_alerts_list_ku(
                active_alerts, settings.max_alerts_per_user
            )
        )
        markup = my_alerts_keyboard(active_alerts)
        if update.callback_query:
            await update.callback_query.answer(
                "گەیشتوویتە زۆرترین سنووری ئاگادارکەرەوە!", show_alert=True
            )
            await update.callback_query.edit_message_text(
                limit_msg, parse_mode="HTML", reply_markup=markup
            )
        elif update.message:
            await update.message.reply_text(
                limit_msg, parse_mode="HTML", reply_markup=markup
            )
        return ConversationHandler.END

    prompt_text = (
        "🔔 <b>دروستکردنی ئاگادارکەرەوەی تایبەت (هەنگاوی ١ لە ٣)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "تکایە ئەو دراوە یان جۆرە زێڕە هەڵبژێرە کە دەتەوێت چاودێری نرخەکەی بکەیت:"
    )
    markup = alert_asset_selection_keyboard()

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(
            prompt_text, parse_mode="HTML", reply_markup=markup
        )
    elif update.message:
        await update.message.reply_text(
            prompt_text, parse_mode="HTML", reply_markup=markup
        )

    return SELECT_ALERT_ASSET


async def switch_alert_asset_page_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Toggle between major currencies/gold ('main') and all other currencies/cities ('more')."""
    query = update.callback_query
    if query is None or not query.data:
        return SELECT_ALERT_ASSET
    page = query.data.split(":", 1)[1]
    await query.answer()
    await query.edit_message_reply_markup(
        reply_markup=alert_asset_selection_keyboard(page=page)
    )
    return SELECT_ALERT_ASSET


async def select_alert_asset_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Step 2: Store asset, show its current live price immediately, and ask for condition."""
    query = update.callback_query
    if query is None or not query.data:
        return ConversationHandler.END

    asset_code = query.data.split(":", 1)[1].upper()
    if asset_code not in ASSETS:
        await query.answer("❌ ئەم جۆرە نەدۆزرایەوە.", show_alert=True)
        return ConversationHandler.END

    repo: DatabaseRepository = context.application.bot_data["repo"]
    price_rec = await repo.get_price(asset_code)
    meta = ASSETS[asset_code]
    current_price = price_rec.price if price_rec else meta.seed_price

    context.user_data["alert_asset_code"] = asset_code
    context.user_data["alert_reference_price"] = current_price

    formatted_curr = format_price(current_price, meta.unit_currency)
    text = (
        "🔔 <b>دروستکردنی ئاگادارکەرەوەی تایبەت (هەنگاوی ٢ لە ٣)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 <b>جۆری هەڵبژێردراو:</b> {meta.name_ku}\n"
        f"📊 <b>نرخی ئێستای بازاڕ:</b> <code>{formatted_curr}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "کەی دەتەوێت ئاگادارت بکەینەوە؟ مەرجەکە هەڵبژێرە:"
    )

    await query.answer()
    await query.edit_message_text(
        text, parse_mode="HTML", reply_markup=alert_condition_keyboard()
    )
    return SELECT_ALERT_CONDITION


async def select_alert_condition_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Step 3: Store condition (>= or <=) and prompt user to enter target numeric price."""
    query = update.callback_query
    if query is None or not query.data:
        return ConversationHandler.END

    condition = query.data.split(":", 1)[1]
    if condition not in (">=", "<="):
        await query.answer("❌ مەرجی نادروست.", show_alert=True)
        return ConversationHandler.END

    asset_code = context.user_data.get("alert_asset_code", "USD_100")
    meta = ASSETS.get(asset_code, ASSETS["USD_100"])
    current_price = float(
        context.user_data.get("alert_reference_price", meta.seed_price)
    )
    context.user_data["alert_condition"] = condition

    formatted_curr = format_price(current_price, meta.unit_currency)
    cond_ku = condition_label_ku(condition)

    example_price = (
        int(round(current_price + 1000))
        if meta.unit_currency == "IQD"
        else int(round(current_price + 20))
    )

    text = (
        "🔔 <b>دروستکردنی ئاگادارکەرەوەی تایبەت (هەنگاوی ٣ لە ٣)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 <b>جۆر:</b> {meta.name_ku}\n"
        f"📊 <b>نرخی ئێستا:</b> <code>{formatted_curr}</code>\n"
        f"🎯 <b>مەرج:</b> {cond_ku}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"✍️ تکایە <b>نرخی ئامانج</b> بە ژمارە بنووسە (بە زمانی کوردی یان ئینگلیزی، بۆ نمونە: <code>{example_price}</code>):"
    )

    await query.answer()
    await query.edit_message_text(
        text, parse_mode="HTML", reply_markup=alert_cancel_keyboard()
    )
    return ENTER_ALERT_TARGET


async def receive_alert_target_price(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Step 4: Validate user's target price input and persist the alert in SQLite."""
    if update.message is None or not update.message.text:
        return ENTER_ALERT_TARGET

    raw_text = update.message.text.strip()
    if raw_text in MAIN_MENU_BUTTONS:
        context.user_data.pop("alert_asset_code", None)
        context.user_data.pop("alert_condition", None)
        context.user_data.pop("alert_reference_price", None)
        await update.message.reply_text(
            "ℹ️ دروستکردنی ئاگادارکەرەوە هەڵوەشێنرایەوە. تکایە دووبارە کلیک لە دوگمەکە بکە.",
            reply_markup=main_menu_keyboard(),
        )
        return ConversationHandler.END

    target_val = parse_positive_number(raw_text)
    if target_val is None:
        await update.message.reply_text(
            "⚠️ <b>ژمارەکە نادروستە!</b>\n"
            "تکایە تەنها ژمارەیەکی دروستی گەورەتر لە سفر بنووسە (بۆ نمونە: <code>151500</code> یان <code>١٥١٥٠٠</code>):",
            parse_mode="HTML",
            reply_markup=alert_cancel_keyboard(),
        )
        return ENTER_ALERT_TARGET

    user = update.effective_user
    if user is None:
        return ConversationHandler.END

    repo: DatabaseRepository = context.application.bot_data["repo"]
    settings: Settings = context.application.bot_data["settings"]

    asset_code = context.user_data.get("alert_asset_code", "USD_100")
    condition = context.user_data.get("alert_condition", ">=")
    meta = ASSETS.get(asset_code, ASSETS["USD_100"])
    price_rec = await repo.get_price(asset_code)
    current_price = price_rec.price if price_rec else meta.seed_price

    try:
        alert = await repo.create_alert(
            user_id=user.id,
            asset_code=asset_code,
            condition=condition,
            target_price=target_val,
            created_price=current_price,
            max_alerts=settings.max_alerts_per_user,
        )
    except MaxAlertsExceededError:
        await update.message.reply_text(
            f"⚠️ ببورە، تۆ گەیشتوویتە زۆرترین ژمارەی ئاگادارکەرەوەی چالاک ({settings.max_alerts_per_user}).",
            reply_markup=main_menu_keyboard(),
        )
        return ConversationHandler.END

    context.user_data.pop("alert_asset_code", None)
    context.user_data.pop("alert_condition", None)
    context.user_data.pop("alert_reference_price", None)

    confirm_text = (
        "✅ <b>ئاگادارکەرەوەکەت بە سەرکەوتوویی تۆمارکرا!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 <b>جۆر:</b> {meta.name_ku}\n"
        f"🎯 <b>مەرج:</b> {condition_label_ku(alert.condition)}\n"
        f"🎯 <b>نرخی ئامانج:</b> <code>{format_price(alert.target_price, meta.unit_currency)}</code>\n"
        f"📊 <b>نرخی ئێستا:</b> <code>{format_price(current_price, meta.unit_currency)}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🔔 هەر کاتێک نرخی بازاڕ بگاتە ئەم ئاستە، دەستبەجێ نامەت بۆ دەنێرین."
    )
    await update.message.reply_text(
        confirm_text, parse_mode="HTML", reply_markup=main_menu_keyboard()
    )
    return ConversationHandler.END


async def cancel_alert_flow(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    """Cancel the custom alert creation conversation."""
    context.user_data.pop("alert_asset_code", None)
    context.user_data.pop("alert_condition", None)
    context.user_data.pop("alert_reference_price", None)

    cancel_msg = "❌ دروستکردنی ئاگادارکەرەوە هەڵوەشێنرایەوە."
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(cancel_msg)
    elif update.message:
        await update.message.reply_text(
            cancel_msg, reply_markup=main_menu_keyboard()
        )
    return ConversationHandler.END


async def delete_alert_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle one-click alert deletion from 'ئاگادارکەرەوەکانم' or triggered alert card."""
    query = update.callback_query
    user = update.effective_user
    if query is None or not query.data or user is None:
        return

    alert_id = int(query.data.split(":", 1)[1])
    repo: DatabaseRepository = context.application.bot_data["repo"]
    settings: Settings = context.application.bot_data["settings"]

    deleted = await repo.delete_alert(alert_id, user_id=user.id)
    if deleted:
        await query.answer("🗑 ئاگادارکەرەوەکە سڕایەوە.")
    else:
        await query.answer("⚠️ ئەم ئاگادارکەرەوەیە پێشتر سڕاوەتەوە.")

    # Refresh the user's active alerts list in-place
    alerts = await repo.get_user_active_alerts(user.id)
    text = _format_user_alerts_list_ku(alerts, settings.max_alerts_per_user)
    await query.edit_message_text(
        text, parse_mode="HTML", reply_markup=my_alerts_keyboard(alerts)
    )


async def recreate_alert_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle one-click reactivation of a triggered alert."""
    query = update.callback_query
    user = update.effective_user
    if query is None or not query.data or user is None:
        return

    alert_id = int(query.data.split(":", 1)[1])
    repo: DatabaseRepository = context.application.bot_data["repo"]
    settings: Settings = context.application.bot_data["settings"]

    existing = await repo.get_alert_by_id(alert_id)
    if existing is None or existing.user_id != user.id:
        await query.answer(
            "⚠️ ئەم ئاگادارکەرەوەیە نەدۆزرایەوە.", show_alert=True
        )
        return

    meta = ASSETS.get(existing.asset_code, ASSETS["USD_100"])
    price_rec = await repo.get_price(existing.asset_code)
    current_price = price_rec.price if price_rec else meta.seed_price

    try:
        reactivated = await repo.reactivate_alert(
            alert_id=alert_id,
            user_id=user.id,
            current_price=current_price,
            max_alerts=settings.max_alerts_per_user,
        )
    except MaxAlertsExceededError:
        await query.answer(
            f"⚠️ گەیشتوویتە زۆرترین ژمارەی ئاگادارکەرەوەی چالاک ({settings.max_alerts_per_user})!",
            show_alert=True,
        )
        return

    if reactivated is None:
        await query.answer("⚠️ نەتوانرا چالاک بکرێتەوە.", show_alert=True)
        return

    await query.answer("✅ ئاگادارکەرەوەکە دووبارە چالاککرایەوە!")
    text = (
        "🔄 <b>ئاگادارکەرەوەکە دووبارە چالاککرایەوە!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 <b>جۆر:</b> {meta.name_ku}\n"
        f"🎯 <b>مەرج:</b> {condition_label_ku(reactivated.condition)}\n"
        f"🎯 <b>نرخی ئامانج:</b> <code>{format_price(reactivated.target_price, meta.unit_currency)}</code>\n"
        f"📊 <b>نرخی ئێستا:</b> <code>{format_price(current_price, meta.unit_currency)}</code>"
    )
    await query.edit_message_text(text, parse_mode="HTML")


def build_alert_conversation_handler() -> ConversationHandler:
    """Build the ConversationHandler for creating custom price alerts."""
    return ConversationHandler(
        entry_points=[
            MessageHandler(
                filters.Regex(f"^{BTN_CUSTOM_ALERT}$"), start_alert_flow
            ),
            CommandHandler("alert", start_alert_flow),
            CallbackQueryHandler(start_alert_flow, pattern=r"^alert_new$"),
        ],
        states={
            SELECT_ALERT_ASSET: [
                CallbackQueryHandler(
                    switch_alert_asset_page_callback,
                    pattern=r"^alert_page:(main|more)$",
                ),
                CallbackQueryHandler(
                    select_alert_asset_callback, pattern=r"^alert_asset:.+$"
                ),
            ],
            SELECT_ALERT_CONDITION: [
                CallbackQueryHandler(
                    select_alert_condition_callback,
                    pattern=r"^alert_cond:(>=|<=)$",
                ),
            ],
            ENTER_ALERT_TARGET: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, receive_alert_target_price
                ),
            ],
        },
        fallbacks=[
            CallbackQueryHandler(cancel_alert_flow, pattern=r"^alert_cancel$"),
            CommandHandler("cancel", cancel_alert_flow),
        ],
        allow_reentry=True,
    )
