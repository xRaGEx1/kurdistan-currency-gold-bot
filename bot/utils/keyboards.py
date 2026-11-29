"""Reply keyboards and Inline keyboards in natural Sorani Kurdish."""

from __future__ import annotations

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
)

from bot.config import (
    ASSETS,
    CITY_CODES,
    CURRENCY_CODES,
    GOLD_CODES,
    MAJOR_CURRENCY_CODES,
)
from bot.db.repository import AlertRecord
from bot.utils.text import format_price

# Persistent Main Menu Button Labels (100% Sorani Kurdish)
BTN_LIVE_PRICES = "📊 نرخی ئێستا"
BTN_GOLD_FORECAST = "🔮 پێشبینیی زێڕ و زیو"
BTN_LEGACY_GOLD_FORECAST = "🔮 پێشبینیی نرخی زێڕ"
BTN_CUSTOM_ALERT = "🔔 ئاگادارکەرەوەی تایبەت"
BTN_QUICK_CALC = "🧮 حاسیبەی خێرا"
BTN_MY_ALERTS = "📋 ئاگادارکەرەوەکانم"

MAIN_MENU_BUTTONS = {
    BTN_LIVE_PRICES,
    BTN_GOLD_FORECAST,
    BTN_LEGACY_GOLD_FORECAST,
    BTN_CUSTOM_ALERT,
    BTN_QUICK_CALC,
    BTN_MY_ALERTS,
}


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    """Return persistent main menu ReplyKeyboardMarkup in Sorani Kurdish."""
    keyboard = [
        [BTN_LIVE_PRICES, BTN_GOLD_FORECAST],
        [BTN_QUICK_CALC, BTN_CUSTOM_ALERT],
        [BTN_MY_ALERTS],
    ]
    return ReplyKeyboardMarkup(
        keyboard,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="بڕێک بنووسە (نمونە: ٣٠٠ دۆلار، ٥ مسقاڵ ٢١، ١٠ مسقاڵ زیو)...",
    )


def get_main_keyboard() -> ReplyKeyboardMarkup:
    """Alias for main_menu_keyboard()."""
    return main_menu_keyboard()


def prices_inline_keyboard(active_tab: str = "major") -> InlineKeyboardMarkup:
    """Return inline filter tabs for live prices view."""
    tab = active_tab.lower()
    if tab == "currency":
        tab = "major"

    cities_lbl = (
        "✅ 🏙️ بازاڕی شارەکان" if tab == "cities" else "🏙️ بازاڕی شارەکان"
    )
    major_lbl = (
        "✅ 💵 دراوە سەرەکییەکان" if tab == "major" else "💵 دراوە سەرەکییەکان"
    )
    all_curr_lbl = (
        "✅ 🌍 هەموو دراوەکان"
        if tab == "all_currencies"
        else "🌍 هەموو دراوەکان"
    )
    gold_lbl = "✅ 🪙 زێڕ و زیو" if tab == "gold" else "🪙 زێڕ و زیو"

    keyboard = [
        [
            InlineKeyboardButton(cities_lbl, callback_data="prices:cities"),
            InlineKeyboardButton(major_lbl, callback_data="prices:major"),
        ],
        [
            InlineKeyboardButton(
                all_curr_lbl, callback_data="prices:all_currencies"
            ),
            InlineKeyboardButton(gold_lbl, callback_data="prices:gold"),
        ],
        [
            InlineKeyboardButton(
                "🔄 نوێکردنەوە", callback_data=f"prices:refresh:{tab}"
            )
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


def gold_forecast_inline_keyboard(
    active_tab: str = "gold",
) -> InlineKeyboardMarkup:
    """
    Return inline navigation tabs for the Weekly & Monthly Gold & Silver Forecast view:
      - 'gold':   🥇 زێڕ (هەفتانە و مانگانە)
      - 'silver': 🥈 زیو (هەفتانە و مانگانە)
      - 'news':   📰 لێکدانەوەی ڕووداوە جیهانییەکان
      - 'macro':  🌍 ئاماژە ئابوورییەکان
      - 'refresh:<tab>': 🔄 نوێکردنەوە
    """
    tab = active_tab.lower()
    if tab in ("24h", "7d"):
        tab = "gold"
    elif tab == "ta":
        tab = "macro"

    lbl_gold = (
        "✅ 🥇 زێڕ (هەفتانە و مانگانە)"
        if tab == "gold"
        else "🥇 زێڕ (هەفتانە و مانگانە)"
    )
    lbl_silver = (
        "✅ 🥈 زیو (هەفتانە و مانگانە)"
        if tab == "silver"
        else "🥈 زیو (هەفتانە و مانگانە)"
    )
    lbl_news = (
        "✅ 📰 لێکدانەوەی ڕووداوە جیهانییەکان"
        if tab == "news"
        else "📰 لێکدانەوەی ڕووداوە جیهانییەکان"
    )
    lbl_macro = (
        "✅ 🌍 ئاماژە ئابوورییەکان"
        if tab == "macro"
        else "🌍 ئاماژە ئابوورییەکان"
    )

    keyboard = [
        [
            InlineKeyboardButton(lbl_gold, callback_data="forecast:gold"),
            InlineKeyboardButton(lbl_silver, callback_data="forecast:silver"),
        ],
        [
            InlineKeyboardButton(lbl_news, callback_data="forecast:news"),
        ],
        [
            InlineKeyboardButton(lbl_macro, callback_data="forecast:macro"),
            InlineKeyboardButton(
                "🔄 نوێکردنەوە", callback_data=f"forecast:refresh:{tab}"
            ),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


def _build_asset_grid(
    codes: tuple[str, ...], prefix: str
) -> list[list[InlineKeyboardButton]]:
    rows: list[list[InlineKeyboardButton]] = []
    current_row: list[InlineKeyboardButton] = []
    for code in codes:
        meta = ASSETS[code]
        current_row.append(
            InlineKeyboardButton(
                meta.short_name_ku, callback_data=f"{prefix}:{code}"
            )
        )
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    return rows


def alert_asset_selection_keyboard(page: str = "main") -> InlineKeyboardMarkup:
    """
    Inline keyboard for choosing an asset when creating a custom price alert.
    page='main': Major currencies + Gold & Silver + link to all 16 currencies / city markets.
    page='more': All remaining currencies + City markets + link back to main.
    """
    rows: list[list[InlineKeyboardButton]] = []
    if page == "more":
        other_currencies = tuple(
            c for c in CURRENCY_CODES if c not in MAJOR_CURRENCY_CODES
        )
        rows.extend(_build_asset_grid(other_currencies, "alert_asset"))
        rows.extend(_build_asset_grid(CITY_CODES, "alert_asset"))
        rows.append(
            [
                InlineKeyboardButton(
                    "⬅️ گەڕانەوە بۆ دراوە سەرەکییەکان و زێڕ و زیو",
                    callback_data="alert_page:main",
                )
            ]
        )
    else:
        rows.extend(_build_asset_grid(MAJOR_CURRENCY_CODES, "alert_asset"))
        rows.extend(_build_asset_grid(GOLD_CODES, "alert_asset"))
        rows.append(
            [
                InlineKeyboardButton(
                    "🌍 دراوەکانی تر و بازاڕی شارەکان ⬅️",
                    callback_data="alert_page:more",
                )
            ]
        )

    rows.append(
        [InlineKeyboardButton("❌ هەڵوەشاندنەوە", callback_data="alert_cancel")]
    )
    return InlineKeyboardMarkup(rows)


def alert_condition_keyboard() -> InlineKeyboardMarkup:
    """Inline keyboard for selecting >= or <= alert condition."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "📈 گەیشتە یان بەرزتر بوو لە (≥)",
                    callback_data="alert_cond:>=",
                )
            ],
            [
                InlineKeyboardButton(
                    "📉 دابەزی بۆ یان کەمتر بوو لە (≤)",
                    callback_data="alert_cond:<=",
                )
            ],
            [
                InlineKeyboardButton(
                    "❌ هەڵوەشاندنەوە", callback_data="alert_cancel"
                )
            ],
        ]
    )


def alert_cancel_keyboard() -> InlineKeyboardMarkup:
    """Single cancel button during target price text entry."""
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("❌ هەڵوەشاندنەوە", callback_data="alert_cancel")]]
    )


def my_alerts_keyboard(alerts: list[AlertRecord]) -> InlineKeyboardMarkup:
    """Inline keyboard listing one-click delete buttons for active user alerts."""
    rows: list[list[InlineKeyboardButton]] = []
    for idx, alert in enumerate(alerts, start=1):
        meta = ASSETS.get(alert.asset_code)
        short_name = meta.short_name_ku if meta else alert.asset_code
        unit_curr = meta.unit_currency if meta else "IQD"
        price_str = format_price(alert.target_price, unit_curr)
        cond_sym = "≥" if alert.condition == ">=" else "≤"
        rows.append(
            [
                InlineKeyboardButton(
                    f"🗑 سڕینەوەی #{idx}: {short_name} ({cond_sym} {price_str})",
                    callback_data=f"alert_del:{alert.id}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                "➕ زیادکردنی ئاگادارکەرەوەی نوێ", callback_data="alert_new"
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def triggered_alert_keyboard(alert_id: int) -> InlineKeyboardMarkup:
    """Inline buttons attached to a triggered alert notification to recreate or delete."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "🔄 دووبارە چالاککردنەوە",
                    callback_data=f"alert_recreate:{alert_id}",
                ),
                InlineKeyboardButton(
                    "🗑 سڕینەوە", callback_data=f"alert_del:{alert_id}"
                ),
            ]
        ]
    )


def calc_asset_selection_keyboard(page: str = "main") -> InlineKeyboardMarkup:
    """
    Inline keyboard for choosing currency, gold karat, or silver in Guided Calculator mode.
    """
    rows: list[list[InlineKeyboardButton]] = []
    if page == "more":
        other_currencies = tuple(
            c for c in CURRENCY_CODES if c not in MAJOR_CURRENCY_CODES
        )
        rows.extend(_build_asset_grid(other_currencies, "calc_asset"))
        rows.append(
            [
                InlineKeyboardButton(
                    "⬅️ گەڕانەوە بۆ دراوە سەرەکییەکان و زێڕ و زیو",
                    callback_data="calc_page:main",
                )
            ]
        )
    else:
        rows.extend(_build_asset_grid(MAJOR_CURRENCY_CODES, "calc_asset"))
        rows.extend(_build_asset_grid(GOLD_CODES, "calc_asset"))
        rows.append(
            [
                InlineKeyboardButton(
                    "🌍 دراوەکانی تر (کوێتی، قەتەری، سویدی، کەنەدی...) ⬅️",
                    callback_data="calc_page:more",
                )
            ]
        )

    rows.append(
        [InlineKeyboardButton("❌ هەڵوەشاندنەوە", callback_data="calc_cancel")]
    )
    return InlineKeyboardMarkup(rows)


def calc_unit_keyboard(asset_code: str) -> InlineKeyboardMarkup:
    """Inline keyboard to pick unit/direction for the guided calculator."""
    meta = ASSETS[asset_code]
    if meta.category in ("currency", "city"):
        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        f"💵 بڕی {meta.unit_label_ku} ⬅️ دینار و دۆلار",
                        callback_data="calc_mode:foreign_to_iqd",
                    )
                ],
                [
                    InlineKeyboardButton(
                        f"🇮🇶 بڕی دیناری عێراقی ⬅️ {meta.unit_label_ku}",
                        callback_data="calc_mode:iqd_to_foreign",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "❌ هەڵوەشاندنەوە", callback_data="calc_cancel"
                    )
                ],
            ]
        )

    if asset_code in ("XAU_OZ", "XAG_OZ"):
        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "⚖️ بە ژمارەی ئۆنسە (Ounce)",
                        callback_data="calc_mode:ounce",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "⚖️ بە مسقاڵ (١ مسقاڵ = ٥ گرام)",
                        callback_data="calc_mode:mithqal",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "⚖️ بە گرام (Gram)",
                        callback_data="calc_mode:gram",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "❌ هەڵوەشاندنەوە", callback_data="calc_cancel"
                    )
                ],
            ]
        )

    # Local Mithqal Gold (18K, 21K, 22K, 24K) or Silver (SILVER_GRAM, SILVER_MITHQAL)
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "⚖️ بە مسقاڵ (١ مسقاڵ = ٥ گرام)",
                    callback_data="calc_mode:mithqal",
                )
            ],
            [
                InlineKeyboardButton(
                    "⚖️ بە گرام (Gram)",
                    callback_data="calc_mode:gram",
                )
            ],
            [
                InlineKeyboardButton(
                    "❌ هەڵوەشاندنەوە", callback_data="calc_cancel"
                )
            ],
        ]
    )


def calc_cancel_keyboard() -> InlineKeyboardMarkup:
    """Single cancel button during calculator amount input."""
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("❌ هەڵوەشاندنەوە", callback_data="calc_cancel")]]
    )
