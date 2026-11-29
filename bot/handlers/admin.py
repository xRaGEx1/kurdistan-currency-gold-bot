"""Admin command handlers (/setprice, /updateall, /stats, /broadcast) in Sorani Kurdish."""

from __future__ import annotations

import asyncio
import logging
import re

from telegram import Update
from telegram.error import Forbidden, RetryAfter, TelegramError
from telegram.ext import ContextTypes

from bot.config import ASSETS, Settings
from bot.db.repository import DatabaseRepository
from bot.services.alerts_service import check_and_trigger_alerts
from bot.services.calculator import (
    calculate_mithqal_prices,
    calculate_silver_prices,
)
from bot.utils.text import format_price, parse_positive_number

logger = logging.getLogger(__name__)


async def _require_admin(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> bool:
    """Verify the sender is in ADMIN_IDS; reply with Sorani Kurdish notice if unauthorized."""
    user = update.effective_user
    settings: Settings = context.application.bot_data["settings"]

    if user is None or user.id not in settings.admin_ids:
        if update.message:
            await update.message.reply_text(
                "⛔ ببورە، ئەم فەرمانە تەنها بۆ بەڕێوەبەرانی بۆتەکە ڕێگەپێدراوە."
            )
        return False
    return True


async def setprice_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handle /setprice <CODE> <VALUE> (e.g., /setprice USD_100 150500).
    Updates the price in SQLite, recalculates Mithqal karats if USD_100 or XAU_OZ changed,
    and immediately triggers alert checks.
    """
    if not await _require_admin(update, context):
        return
    if update.message is None:
        return

    args = context.args or []
    if len(args) < 2:
        codes_str = ", ".join(f"<code>{c}</code>" for c in ASSETS)
        await update.message.reply_text(
            "⚠️ <b>شێوازی فەرمانەکە نادروستە!</b>\n"
            "شێوازی دروست: <code>/setprice CODE VALUE</code>\n"
            "نمونە: <code>/setprice USD_100 150500</code>\n\n"
            f"📌 کۆدە بەردەستەکان:\n{codes_str}",
            parse_mode="HTML",
        )
        return

    code = args[0].strip().upper()
    raw_val = " ".join(args[1:])
    val = parse_positive_number(raw_val)

    if code not in ASSETS:
        codes_str = ", ".join(f"<code>{c}</code>" for c in ASSETS)
        await update.message.reply_text(
            f"❌ کۆدی <code>{code}</code> نەناسراوە!\n"
            f"📌 کۆدە دروستەکان:\n{codes_str}",
            parse_mode="HTML",
        )
        return

    if val is None:
        await update.message.reply_text(
            "⚠️ تکایە نرخێکی ژمارەیی دروست بنووسە (گەورەتر لە سفر)."
        )
        return

    repo: DatabaseRepository = context.application.bot_data["repo"]
    updates_to_apply: dict[str, float] = {code: val}

    # If USD_100, XAU_OZ, or XAG_OZ was updated, auto-calculate Mithqal gold and silver prices
    if code in ("USD_100", "XAU_OZ", "XAG_OZ"):
        current_map = await repo.get_prices_map()
        current_map[code] = val
        if code in ("USD_100", "XAU_OZ"):
            mithqals = calculate_mithqal_prices(
                xau_oz=current_map["XAU_OZ"],
                usd_100=current_map["USD_100"],
            )
            updates_to_apply.update(mithqals)
        if code in ("USD_100", "XAG_OZ"):
            silvers = calculate_silver_prices(
                xag_oz=current_map["XAG_OZ"],
                usd_100=current_map["USD_100"],
            )
            updates_to_apply.update(silvers)

    updated_records = await repo.update_prices_bulk(
        updates_to_apply, source="admin"
    )
    triggered = await check_and_trigger_alerts(repo, bot=context.bot)

    lines = [
        "✅ <b>نرخ بە سەرکەوتوویی نوێکرایەوە!</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for upd_code, rec in updated_records.items():
        meta = ASSETS[upd_code]
        lines.append(
            f"• <b>{meta.short_name_ku} (<code>{upd_code}</code>):</b> "
            f"<code>{format_price(rec.price, rec.unit_currency)}</code> "
            f"(پێشتر: <code>{format_price(rec.previous_price, rec.unit_currency)}</code>)"
        )
    lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━━━",
            f"🔔 ئاگادارکەرەوەی چالاکبوو لەم نوێکردنەوەیەدا: <b>{len(triggered)}</b>",
        ]
    )
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


def parse_updateall_payload(text: str) -> dict[str, float]:
    """
    Parse multi-line key-value pairs from /updateall message.
    Supports formats like:
      USD_100 150500
      EUR_100 = 162000
      GOLD_21K: 565,000
    """
    updates: dict[str, float] = {}
    lines = text.splitlines()
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if line.lower().startswith("/updateall"):
            line = re.sub(r"^/updateall(?:@\S+)?", "", line, flags=re.IGNORECASE).strip()
            if not line:
                continue

        match = re.match(r"^([A-Za-z0-9_]+)\s*[:=\s]\s*(.+)$", line)
        if not match:
            continue
        code = match.group(1).strip().upper()
        val = parse_positive_number(match.group(2))
        if code in ASSETS and val is not None:
            updates[code] = val

    return updates


async def updateall_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Handle /updateall multi-line batch price update command and trigger alert checks.
    """
    if not await _require_admin(update, context):
        return
    if update.message is None or not update.message.text:
        return

    parsed_updates = parse_updateall_payload(update.message.text)
    if not parsed_updates:
        await update.message.reply_text(
            "⚠️ <b>هیچ نرخێکی دروست نەدۆزرایەوە!</b>\n\n"
            "تکایە لە ژێر فەرمانی <code>/updateall</code> نرخەکان دێڕ بە دێڕ بنووسە، بۆ نمونە:\n"
            "<pre>/updateall\n"
            "USD_100 150750\n"
            "EUR_100 162500\n"
            "GBP_100 191000\n"
            "TRY_100 4450\n"
            "TOMAN_100K 2300\n"
            "XAU_OZ 2665\n"
            "GOLD_21K 565000</pre>",
            parse_mode="HTML",
        )
        return

    repo: DatabaseRepository = context.application.bot_data["repo"]

    # If USD_100 or XAU_OZ was updated, auto-compute any Mithqal karats not explicitly provided
    if "USD_100" in parsed_updates or "XAU_OZ" in parsed_updates:
        current_map = await repo.get_prices_map()
        current_map.update(parsed_updates)
        mithqals = calculate_mithqal_prices(
            xau_oz=current_map["XAU_OZ"],
            usd_100=current_map["USD_100"],
        )
        for g_code, g_val in mithqals.items():
            if g_code not in parsed_updates:
                parsed_updates[g_code] = g_val

    updated_records = await repo.update_prices_bulk(
        parsed_updates, source="admin"
    )
    triggered = await check_and_trigger_alerts(repo, bot=context.bot)

    lines = [
        f"✅ <b>کۆی {len(updated_records)} نرخ بە سەرکەوتوویی نوێکرانەوە!</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for code, rec in updated_records.items():
        meta = ASSETS[code]
        lines.append(
            f"• <b>{meta.short_name_ku}:</b> <code>{format_price(rec.price, rec.unit_currency)}</code>"
        )
    lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━━━",
            f"🔔 ئاگادارکەرەوەی چالاکبوو: <b>{len(triggered)}</b>",
        ]
    )
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def stats_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Display bot usage and alert statistics to administrators (/stats)."""
    if not await _require_admin(update, context):
        return
    if update.message is None:
        return

    repo: DatabaseRepository = context.application.bot_data["repo"]
    stats = await repo.get_stats()

    text = (
        "📈 <b>ئاماری گشتیی بۆتی نرخی دراو و زێڕ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 <b>کۆی گشتیی بەکارهێنەران:</b> <code>{stats.total_users:,}</code>\n"
        f"✅ <b>بەکارهێنەرە چالاکەکان:</b> <code>{stats.active_users:,}</code>\n"
        f"🔔 <b>ئاگادارکەرەوە چالاکەکان:</b> <code>{stats.active_alerts:,}</code>\n"
        f"📨 <b>ئاگادارکەرەوە نێردراوەکان:</b> <code>{stats.triggered_alerts:,}</code>\n"
        f"🕒 <b>دوایین نوێکردنەوەی نرخ:</b> <code>{stats.last_price_update or 'نییە'}</code>"
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def broadcast_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Safely broadcast an announcement message to all active users (/broadcast <message>)
    with rate-limit handling.
    """
    if not await _require_admin(update, context):
        return
    if update.message is None or not update.message.text:
        return

    raw_text = re.sub(
        r"^/broadcast(?:@\S+)?", "", update.message.text, flags=re.IGNORECASE
    ).strip()

    if not raw_text and update.message.reply_to_message:
        raw_text = (
            update.message.reply_to_message.text
            or update.message.reply_to_message.caption
            or ""
        ).strip()

    if not raw_text:
        await update.message.reply_text(
            "⚠️ <b>تکایە دەقی ڕاگەیاندنەکە بنووسە!</b>\n"
            "نمونە: <code>/broadcast نرخی دۆلار لە بازاڕی هەولێر و سلێمانی گۆڕانکاری بەسەردا هات.</code>",
            parse_mode="HTML",
        )
        return

    repo: DatabaseRepository = context.application.bot_data["repo"]
    user_ids = await repo.get_all_active_user_ids()

    if not user_ids:
        await update.message.reply_text("ℹ️ هیچ بەکارهێنەرێکی چالاک لە داتابەیسدا نییە.")
        return

    status_msg = await update.message.reply_text(
        f"⏳ ناردنی ڕاگەیاندن بۆ <code>{len(user_ids)}</code> بەکارهێنەر دەستیپێکرد...",
        parse_mode="HTML",
    )

    broadcast_body = (
        "📢 <b>ڕاگەیاندنی تایبەت</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{raw_text}"
    )

    sent_count = 0
    failed_count = 0

    for uid in user_ids:
        try:
            await context.bot.send_message(
                chat_id=uid,
                text=broadcast_body,
                parse_mode="HTML",
            )
            sent_count += 1
        except RetryAfter as retry_exc:
            await asyncio.sleep(float(retry_exc.retry_after) + 0.5)
            try:
                await context.bot.send_message(
                    chat_id=uid,
                    text=broadcast_body,
                    parse_mode="HTML",
                )
                sent_count += 1
            except Exception:
                failed_count += 1
        except Forbidden:
            # User blocked the bot; mark inactive
            await repo.set_user_active(uid, False)
            failed_count += 1
        except TelegramError as exc:
            logger.warning("Broadcast to %s failed: %s", uid, exc)
            failed_count += 1

        # Safe rate limit (20 messages/second max)
        await asyncio.sleep(0.05)

    await status_msg.edit_text(
        "✅ <b>ناردنی ڕاگەیاندن کۆتایی هات!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📨 <b>سەرکەوتوو:</b> <code>{sent_count}</code>\n"
        f"❌ <b>شکستخواردوو / بلۆککراو:</b> <code>{failed_count}</code>",
        parse_mode="HTML",
    )
