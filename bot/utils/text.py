"""Sorani Kurdish text formatting, digit normalization, and timezone helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bot.config import (
    ASSETS,
    CITY_CODES,
    CURRENCY_CODES,
    GOLD_CODES,
    MAJOR_CURRENCY_CODES,
    PURE_GOLD_CODES,
    SILVER_CODES,
)

# Translation table converting Kurdish/Arabic-Indic (٠-٩) and Persian (۰-۹) digits to ASCII (0-9)
_DIGIT_TRANSLATION = str.maketrans(
    {
        "٠": "0",
        "١": "1",
        "٢": "2",
        "٣": "3",
        "٤": "4",
        "٥": "5",
        "٦": "6",
        "٧": "7",
        "٨": "8",
        "٩": "9",
        "۰": "0",
        "۱": "1",
        "۲": "2",
        "۳": "3",
        "۴": "4",
        "۵": "5",
        "۶": "6",
        "۷": "7",
        "۸": "8",
        "۹": "9",
        "٫": ".",
        "،": ",",
    }
)


def get_baghdad_tz() -> timezone | ZoneInfo:
    """Return Asia/Baghdad timezone with fallback to fixed UTC+03:00."""
    try:
        return ZoneInfo("Asia/Baghdad")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=3), name="Asia/Baghdad")


def now_baghdad_str() -> str:
    """Return current timestamp formatted in Asia/Baghdad timezone."""
    now = datetime.now(get_baghdad_tz())
    return now.strftime("%Y-%m-%d %H:%M:%S")


def normalize_digits(text: str) -> str:
    """Convert Kurdish and Arabic/Persian numerals in text to standard English digits (0-9)."""
    if not text:
        return ""
    return text.translate(_DIGIT_TRANSLATION)


def parse_positive_number(text: str) -> float | None:
    """Parse a positive number from user input after normalizing Kurdish digits and commas."""
    if not text:
        return None
    normalized = normalize_digits(text).strip()
    # Remove thousand separators (commas, underscores, spaces)
    cleaned = re.sub(r"[,_\s]+", "", normalized)
    # Strip optional leading or trailing currency symbols/words
    cleaned = re.sub(
        r"^(\$|usd|iqd)+|(دینار|دۆلار|iqd|usd|\$)+$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    try:
        val = float(cleaned)
        if val <= 0 or val != val or val == float("inf"):
            return None
        return val
    except ValueError:
        return None


def format_number(amount: float, decimals: int = 0) -> str:
    """Format a number with thousand separators."""
    if decimals <= 0 or abs(amount - round(amount)) < 1e-6:
        return f"{int(round(amount)):,}"
    return f"{amount:,.{decimals}f}"


def format_price(amount: float, unit_currency: str = "IQD") -> str:
    """Format a price with thousand separators and Sorani Kurdish unit label."""
    curr = unit_currency.upper()
    if curr == "USD":
        if abs(amount - round(amount)) < 1e-6:
            return f"${int(round(amount)):,}"
        return f"${amount:,.2f}"
    return f"{int(round(amount)):,} دینار"


def direction_indicator(current: float, previous: float) -> str:
    """Return visual direction indicator comparing current price vs previous price."""
    diff = current - previous
    if diff > 1e-6:
        return "🟢 ▲"
    if diff < -1e-6:
        return "🔴 ▼"
    return "⚪️ ➖"


def condition_label_ku(condition: str) -> str:
    """Return natural Sorani Kurdish description of an alert condition."""
    if condition == ">=":
        return "📈 گەیشتە یان بەرزتر بوو لە"
    return "📉 دابەزی بۆ یان کەمتر بوو لە"


def _format_price_row(code: str, rec) -> str:
    meta = ASSETS[code]
    arrow = direction_indicator(rec.price, rec.previous_price)
    formatted_val = format_price(rec.price, rec.unit_currency)
    diff = rec.price - rec.previous_price
    diff_str = ""
    if abs(diff) > 1e-6:
        sign = "+" if diff > 0 else "-"
        diff_val = format_number(
            abs(diff), decimals=2 if rec.unit_currency == "USD" else 0
        )
        diff_str = f" ({sign}{diff_val})"
    pin_tag = " 📌" if getattr(rec, "source", "") == "admin" else ""
    return f"{arrow} <b>{meta.name_ku}:</b> <code>{formatted_val}</code>{diff_str}{pin_tag}"


def format_prices_message(
    prices_dict: dict,
    filter_category: str | None = None,
) -> str:
    """
    Build the Sorani Kurdish live prices board message.
    filter_category supports:
      - 'cities': City markets (Erbil, Sulaymaniyah, Duhok, Baghdad, Basra)
      - 'major' or 'currency': Major currencies in Kurdistan market + Gold/Silver summary
      - 'all_currencies': All 16 tracked currencies
      - 'gold': Gold (Ounce + 18K/21K/22K/24K Mithqal) & Silver (Ounce + Gram + Mithqal) + Gold/Silver Ratio
      - None or 'all': Summary of City Markets, Major Currencies, Gold & Silver
    """
    tab = (filter_category or "major").lower()

    if tab == "cities":
        title = "🏙️ <b>نرخی ١٠٠ دۆلار لە بۆرسەکانی هەرێمی کوردستان و عێراق</b>"
        target_sections = [
            ("🏙️ <b>بازاڕی شارەکان (١٠٠ دۆلاری ئەمریکی):</b>", CITY_CODES)
        ]
    elif tab in ("major", "currency"):
        title = "💵 <b>نرخی دراوە سەرەکییەکان لە بازاڕی هەرێمی کوردستان</b>"
        target_sections = [
            (
                "💵 <b>دراوە سەرەکییەکان (بە دیناری عێراقی):</b>",
                MAJOR_CURRENCY_CODES,
            ),
            (
                "🪙 <b>پوختەی نرخی زێڕ و زیو (مسقاڵ = ٥ گرام):</b>",
                ("XAU_OZ", "GOLD_21K", "GOLD_18K", "XAG_OZ", "SILVER_MITHQAL"),
            ),
        ]
    elif tab == "all_currencies":
        title = "🌍 <b>نرخی هەموو دراوەکان لە بازاڕی کوردستان و عێراق (١٦ دراو)</b>"
        target_sections = [
            (
                "🌍 <b>هەموو دراوە بازرگانییەکان (بە دیناری عێراقی):</b>",
                CURRENCY_CODES,
            )
        ]
    elif tab == "gold":
        title = "🪙 <b>نرخی زێڕ و زیو لە بازاڕی هەرێمی کوردستان و جیهان</b>"
        target_sections = [
            (
                "🥇 <b>زێڕ (ئۆنسەی جیهانی و مسقاڵی ٥ گرامی):</b>",
                PURE_GOLD_CODES,
            ),
            (
                "🥈 <b>زیو (ئۆنسەی جیهانی، گرام و مسقاڵی ٥ گرامی):</b>",
                SILVER_CODES,
            ),
            ("💵 <b>نرخی دۆلاری هەژمارکراو:</b>", ("USD_100",)),
        ]
    else:
        title = "📊 <b>نرخی ئێستای بازاڕەکانی کوردستان و عێراق</b>"
        target_sections = [
            ("🏙️ <b>بازاڕی شارەکان (١٠٠$):</b>", CITY_CODES),
            ("💵 <b>دراوە سەرەکییەکان:</b>", MAJOR_CURRENCY_CODES),
            ("🪙 <b>زێڕ و زیو (ئۆنسە و مسقاڵ):</b>", GOLD_CODES),
        ]

    lines: list[str] = [title, "━━━━━━━━━━━━━━━━━━━━"]
    latest_timestamp = ""

    for rec in prices_dict.values():
        if getattr(rec, "updated_at", "") > latest_timestamp:
            latest_timestamp = rec.updated_at

    for section_header, code_list in target_sections:
        sec_rows: list[str] = []
        for code in code_list:
            rec = prices_dict.get(code)
            if rec is None:
                continue
            sec_rows.append(_format_price_row(code, rec))
        if sec_rows:
            lines.append(f"\n{section_header}")
            lines.extend(sec_rows)

    # Display Gold/Silver Ratio whenever viewing the Gold & Silver tab (or full board)
    if tab in ("gold", "all"):
        xau_rec = prices_dict.get("XAU_OZ")
        xag_rec = prices_dict.get("XAG_OZ")
        if xau_rec and xag_rec and xag_rec.price > 0:
            ratio = xau_rec.price / xag_rec.price
            lines.append(
                f"\n⚖️ <b>ڕێژەی زێڕ بۆ زیو (Gold/Silver Ratio):</b> <code>{ratio:.1f}</code> "
                f"<i>(١ ئۆنسە زێڕ = {ratio:.1f} ئۆنسە زیو)</i>"
            )

    if not latest_timestamp:
        latest_timestamp = now_baghdad_str()

    lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━━━",
            "🟢 ▲ بەرزبووەتەوە | 🔴 ▼ دابەزیوە | ⚪️ ➖ جێگیرە",
            f"🕒 کاتی نوێکردنەوە: <code>{latest_timestamp}</code> (بە کاتی هەولێر/بەغدا)",
        ]
    )
    return "\n".join(lines)
