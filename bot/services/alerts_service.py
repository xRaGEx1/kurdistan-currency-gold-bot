"""Alert evaluation service for checking active alerts and dispatching Sorani Kurdish notifications."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from bot.config import ASSETS
from bot.db.repository import AlertRecord, DatabaseRepository
from bot.utils.keyboards import triggered_alert_keyboard
from bot.utils.text import condition_label_ku, format_price, now_baghdad_str

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TriggeredAlertResult:
    """Represents an alert that met its target threshold during an evaluation pass."""

    alert: AlertRecord
    current_price: float
    notification_text: str


def should_trigger_alert(
    condition: str, current_price: float, target_price: float
) -> bool:
    """
    Return True if current_price satisfies the alert condition against target_price.
    Supports '>=' (reached or exceeded) and '<=' (dropped to or below).
    """
    if condition == ">=":
        return current_price >= target_price - 1e-9
    if condition == "<=":
        return current_price <= target_price + 1e-9
    raise ValueError(f"Unsupported condition: {condition}")


def format_alert_notification_ku(
    alert: AlertRecord, current_price: float
) -> str:
    """Build a Sorani Kurdish alert notification message when an alert fires."""
    meta = ASSETS.get(alert.asset_code)
    asset_name = meta.name_ku if meta else alert.asset_code
    unit_currency = meta.unit_currency if meta else "IQD"

    cond_text = condition_label_ku(alert.condition)
    target_str = format_price(alert.target_price, unit_currency)
    current_str = format_price(current_price, unit_currency)

    return "\n".join(
        [
            "🔔 <b>ئاگادارکەرەوەی نرخ چالاک بوو!</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"📌 <b>جۆر:</b> {asset_name}",
            f"🎯 <b>مەرجی دیاریکراو:</b> {cond_text}",
            f"🎯 <b>نرخی ئامانج:</b> <code>{target_str}</code>",
            f"📊 <b>نرخی ئێستای بازاڕ:</b> <code>{current_str}</code>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"🕒 کات: <code>{now_baghdad_str()}</code>",
            "ℹ️ <i>ئەم ئاگادارکەرەوەیە ڕاگیرا بۆ ئەوەی دووبارە نامەت بۆ نەیەتەوە. دەتوانیت لە خوارەوە دووبارە چالاکی بکەیتەوە:</i>",
        ]
    )


async def check_and_trigger_alerts(
    repo: DatabaseRepository,
    bot: Any | None = None,
) -> list[TriggeredAlertResult]:
    """
    Evaluate all active, untriggered alerts against the latest prices in SQLite.
    When an alert condition is met:
      1. Atomically mark it as triggered in the database so it never double-fires.
      2. If a Telegram Bot instance is supplied, send the Sorani Kurdish alert notification
         with inline buttons to recreate or delete the alert.
    """
    active_alerts = await repo.get_all_active_alerts()
    if not active_alerts:
        return []

    prices_map = await repo.get_prices_map()
    triggered_results: list[TriggeredAlertResult] = []

    for alert in active_alerts:
        current_price = prices_map.get(alert.asset_code)
        if current_price is None:
            continue

        if should_trigger_alert(alert.condition, current_price, alert.target_price):
            marked = await repo.mark_alert_triggered(alert.id)
            if not marked:
                # Already marked by a concurrent check
                continue

            msg_text = format_alert_notification_ku(alert, current_price)
            result = TriggeredAlertResult(
                alert=alert,
                current_price=current_price,
                notification_text=msg_text,
            )
            triggered_results.append(result)

            if bot is not None:
                try:
                    await bot.send_message(
                        chat_id=alert.user_id,
                        text=msg_text,
                        parse_mode="HTML",
                        reply_markup=triggered_alert_keyboard(alert.id),
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed to deliver alert #%s to user %s: %s",
                        alert.id,
                        alert.user_id,
                        exc,
                    )

    return triggered_results
