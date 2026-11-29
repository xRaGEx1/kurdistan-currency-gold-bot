"""/start and /help command handlers in natural Sorani Kurdish."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from bot.db.repository import DatabaseRepository
from bot.utils.keyboards import main_menu_keyboard

WELCOME_TEXT_KU = (
    "👋 <b>بەخێربێیت بۆ بۆتی نرخی دراو، زێڕ و زیو لە هەرێمی کوردستان و عێراق!</b>\n"
    "━━━━━━━━━━━━━━━━━━━━\n"
    "لە ڕێگەی ئەم بۆتەوە دەتوانیت بە شێوەیەکی ڕاستەوخۆ ئاگاداری نرخی بازاڕ و بۆرسەکان بیت:\n\n"
    "📊 <b>نرخی ئێستا:</b>\n"
    "• 🏙️ <b>بازاڕی شارەکان:</b> هەولێر، سلێمانی، دهۆک، بەغدا (کیفاح)، و بەسرە.\n"
    "• 🌍 <b>١٦ دراوی جیهانی و ناوچەیی:</b> دۆلار، یۆرۆ، پاوەند، لیرەی تورکی، تمەن، ڕیاڵی سعودی و قەتەری، درهەمی ئیماراتی، دیناری ئوردنی و کوێتی، کرۆنی سویدی و نەرویجی، فرانکی سویسری، دۆلاری کەنەدی و ئوسترالی، و لیرەی سووری.\n"
    "• 🪙 <b>زێڕ و زیو:</b> ئۆنسەی جیهانیی زێڕ و زیو، مسقاڵی زێڕ (عەیارە ١٨، ٢١، ٢٢، ٢٤)، مسقاڵ و گرامی زیو، و ڕێژەی زێڕ بۆ زیو.\n\n"
    "🔮 <b>پێشبینیی زێڕ و زیو:</b>\n"
    "پێشبینیی هەفتانە (٧ ڕۆژ) و مانگانە (٣٠ ڕۆژ) بۆ زێڕ و زیو لەسەر بنەمای شیکاریی تەکنیکی، پێوەرە ئابوورییەکان (DXY, US10Y, Oil) و هەواڵە جیهانییەکان.\n\n"
    "🔔 <b>ئاگادارکەرەوەی تایبەت:</b>\n"
    "نرخێکی ئامانج دیاری بکە تاوەکو بۆتەکە دەستبەجێ ئاگادارت بکاتەوە.\n\n"
    "🧮 <b>حاسیبەی خێرا (ژمێریار):</b>\n"
    "لە مێنوی خوارەوە یان <b>ڕاستەوخۆ لە چاتدا بنووسە</b> بۆ نمونە:\n"
    "• <code>٣٠٠ دۆلار</code> یان <code>٢ وەرەقە</code> یان <code>150,000 دینار</code>\n"
    "• <code>٥ مسقاڵ ٢١</code> یان <code>١٠ گرام ١٨</code>\n"
    "• <code>١٠ مسقاڵ زیو</code> یان <code>١٠٠ گرام زیو</code>\n"
    "━━━━━━━━━━━━━━━━━━━━\n"
    "👇 تکایە یەکێک لە دوگمەکانی خوارەوە هەڵبژێرە:"
)


async def start_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle /start and /help commands."""
    user = update.effective_user
    repo: DatabaseRepository = context.application.bot_data["repo"]

    if user is not None:
        await repo.upsert_user(
            user_id=user.id,
            username=user.username,
            first_name=user.first_name,
        )

    if update.message:
        await update.message.reply_text(
            WELCOME_TEXT_KU,
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
