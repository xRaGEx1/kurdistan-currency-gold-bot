"""Configuration, environment loading, and tracked asset catalog for Kurdistan/Iraq market."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class AssetMeta:
    """Metadata describing a tracked currency, city market rate, gold, or silver asset."""

    code: str
    category: str  # 'city' | 'currency' | 'gold'
    name_ku: str
    short_name_ku: str
    base_amount: float
    unit_currency: str  # 'IQD' | 'USD'
    unit_label_ku: str
    seed_price: float
    symbol: str = ""
    karat: int | None = None
    is_major: bool = False
    fx_iso: str | None = None  # ISO currency code for USD cross-rate math
    metal: str | None = None  # 'gold' | 'silver'


# Canonical ordered dictionary of all tracked assets in Kurdistan/Iraq market standards
ASSETS: dict[str, AssetMeta] = {
    # -------------------------------------------------------------------------
    # 1. City Markets (100 USD Parallel Market Rate across Kurdistan & Iraq)
    # -------------------------------------------------------------------------
    "USD_ERBIL": AssetMeta(
        code="USD_ERBIL",
        category="city",
        name_ku="🏙️ هەولێر - بۆرسە (١٠٠$)",
        short_name_ku="هەولێر (١٠٠$)",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دۆلار",
        seed_price=150500.0,
        symbol="$",
    ),
    "USD_SULI": AssetMeta(
        code="USD_SULI",
        category="city",
        name_ku="🏙️ سلێمانی - بازاڕی دۆلارەکە (١٠٠$)",
        short_name_ku="سلێمانی (١٠٠$)",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دۆلار",
        seed_price=150600.0,
        symbol="$",
    ),
    "USD_DUHOK": AssetMeta(
        code="USD_DUHOK",
        category="city",
        name_ku="🏙️ دهۆک - بۆرسە (١٠٠$)",
        short_name_ku="دهۆک (١٠٠$)",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دۆلار",
        seed_price=150500.0,
        symbol="$",
    ),
    "USD_BAGHDAD": AssetMeta(
        code="USD_BAGHDAD",
        category="city",
        name_ku="🏙️ بەغدا - کیفاح و حارسیە (١٠٠$)",
        short_name_ku="بەغدا - کیفاح (١٠٠$)",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دۆلار",
        seed_price=150400.0,
        symbol="$",
    ),
    "USD_BASRA": AssetMeta(
        code="USD_BASRA",
        category="city",
        name_ku="🏙️ بەسرە - بۆرسە (١٠٠$)",
        short_name_ku="بەسرە (١٠٠$)",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دۆلار",
        seed_price=150450.0,
        symbol="$",
    ),
    # -------------------------------------------------------------------------
    # 2. All Traded Currencies in Kurdistan/Iraq Market (in IQD)
    # -------------------------------------------------------------------------
    "USD_100": AssetMeta(
        code="USD_100",
        category="currency",
        name_ku="🇺🇸 ١٠٠ دۆلاری ئەمریکی ($100)",
        short_name_ku="🇺🇸 ١٠٠ دۆلار",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دۆلار",
        seed_price=150500.0,
        symbol="$",
        is_major=True,
        fx_iso="USD",
    ),
    "EUR_100": AssetMeta(
        code="EUR_100",
        category="currency",
        name_ku="🇪🇺 ١٠٠ یۆرۆ (€100)",
        short_name_ku="🇪🇺 ١٠٠ یۆرۆ",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="یۆرۆ",
        seed_price=162000.0,
        symbol="€",
        is_major=True,
        fx_iso="EUR",
    ),
    "GBP_100": AssetMeta(
        code="GBP_100",
        category="currency",
        name_ku="🇬🇧 ١٠٠ پاوەندی بەریتانی (£100)",
        short_name_ku="🇬🇧 ١٠٠ پاوەند",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="پاوەند",
        seed_price=190500.0,
        symbol="£",
        is_major=True,
        fx_iso="GBP",
    ),
    "TRY_100": AssetMeta(
        code="TRY_100",
        category="currency",
        name_ku="🇹🇷 ١٠٠ لیرەی تورکی",
        short_name_ku="🇹🇷 ١٠٠ لیرە",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="لیرەی تورکی",
        seed_price=4400.0,
        symbol="₺",
        is_major=True,
        fx_iso="TRY",
    ),
    "TOMAN_100K": AssetMeta(
        code="TOMAN_100K",
        category="currency",
        name_ku="🇮🇷 ١٠٠ هەزار تمەنی ئێرانی (نەقد)",
        short_name_ku="🇮🇷 ١٠٠ هەزار تمەن",
        base_amount=100000.0,
        unit_currency="IQD",
        unit_label_ku="تمەن",
        seed_price=2250.0,
        symbol="تمەن",
        is_major=True,
        fx_iso="IRR",
    ),
    "SAR_100": AssetMeta(
        code="SAR_100",
        category="currency",
        name_ku="🇸🇦 ١٠٠ ڕیاڵی سعودی",
        short_name_ku="🇸🇦 ١٠٠ ڕیاڵی سعودی",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="ڕیاڵی سعودی",
        seed_price=40100.0,
        symbol="SAR",
        is_major=True,
        fx_iso="SAR",
    ),
    "AED_100": AssetMeta(
        code="AED_100",
        category="currency",
        name_ku="🇦🇪 ١٠٠ درهەمی ئیماراتی",
        short_name_ku="🇦🇪 ١٠٠ درهەم",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="درهەمی ئیماراتی",
        seed_price=41000.0,
        symbol="AED",
        is_major=True,
        fx_iso="AED",
    ),
    "JOD_100": AssetMeta(
        code="JOD_100",
        category="currency",
        name_ku="🇯🇴 ١٠٠ دیناری ئوردنی",
        short_name_ku="🇯🇴 ١٠٠ دیناری ئوردنی",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دیناری ئوردنی",
        seed_price=212250.0,
        symbol="JOD",
        is_major=True,
        fx_iso="JOD",
    ),
    "KWD_100": AssetMeta(
        code="KWD_100",
        category="currency",
        name_ku="🇰🇼 ١٠٠ دیناری کوێتی",
        short_name_ku="🇰🇼 ١٠٠ دیناری کوێتی",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دیناری کوێتی",
        seed_price=490000.0,
        symbol="KWD",
        is_major=False,
        fx_iso="KWD",
    ),
    "QAR_100": AssetMeta(
        code="QAR_100",
        category="currency",
        name_ku="🇶🇦 ١٠٠ ڕیاڵی قەتەری",
        short_name_ku="🇶🇦 ١٠٠ ڕیاڵی قەتەری",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="ڕیاڵی قەتەری",
        seed_price=41350.0,
        symbol="QAR",
        is_major=False,
        fx_iso="QAR",
    ),
    "SEK_100": AssetMeta(
        code="SEK_100",
        category="currency",
        name_ku="🇸🇪 ١٠٠ کرۆنی سویدی",
        short_name_ku="🇸🇪 ١٠٠ کرۆنی سویدی",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="کرۆنی سویدی",
        seed_price=14300.0,
        symbol="SEK",
        is_major=False,
        fx_iso="SEK",
    ),
    "NOK_100": AssetMeta(
        code="NOK_100",
        category="currency",
        name_ku="🇳🇴 ١٠٠ کرۆنی نەرویجی",
        short_name_ku="🇳🇴 ١٠٠ کرۆنی نەرویجی",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="کرۆنی نەرویجی",
        seed_price=13800.0,
        symbol="NOK",
        is_major=False,
        fx_iso="NOK",
    ),
    "CHF_100": AssetMeta(
        code="CHF_100",
        category="currency",
        name_ku="🇨🇭 ١٠٠ فرانکی سویسری",
        short_name_ku="🇨🇭 ١٠٠ فرانکی سویسری",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="فرانکی سویسری",
        seed_price=170500.0,
        symbol="CHF",
        is_major=False,
        fx_iso="CHF",
    ),
    "CAD_100": AssetMeta(
        code="CAD_100",
        category="currency",
        name_ku="🇨🇦 ١٠٠ دۆلاری کەنەدی",
        short_name_ku="🇨🇦 ١٠٠ دۆلاری کەنەدی",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دۆلاری کەنەدی",
        seed_price=108500.0,
        symbol="CAD",
        is_major=False,
        fx_iso="CAD",
    ),
    "AUD_100": AssetMeta(
        code="AUD_100",
        category="currency",
        name_ku="🇦🇺 ١٠٠ دۆلاری ئوسترالی",
        short_name_ku="🇦🇺 ١٠٠ دۆلاری ئوسترالی",
        base_amount=100.0,
        unit_currency="IQD",
        unit_label_ku="دۆلاری ئوسترالی",
        seed_price=98000.0,
        symbol="AUD",
        is_major=False,
        fx_iso="AUD",
    ),
    "SYP_1M": AssetMeta(
        code="SYP_1M",
        category="currency",
        name_ku="🇸🇾 ١ ملیۆن لیرەی سووری",
        short_name_ku="🇸🇾 ١ ملیۆن لیرەی سووری",
        base_amount=1000000.0,
        unit_currency="IQD",
        unit_label_ku="لیرەی سووری",
        seed_price=102500.0,
        symbol="SYP",
        is_major=False,
        fx_iso="SYP",
    ),
    # -------------------------------------------------------------------------
    # 3. Gold & Silver (Global Ounces in USD + Kurdistan Local Mithqal/Gram in IQD)
    # -------------------------------------------------------------------------
    "XAU_OZ": AssetMeta(
        code="XAU_OZ",
        category="gold",
        name_ku="🥇 ئۆنسەی زێڕی جیهانی (XAU)",
        short_name_ku="🥇 ئۆنسەی زێڕ",
        base_amount=1.0,
        unit_currency="USD",
        unit_label_ku="ئۆنسە",
        seed_price=2650.0,
        symbol="$",
        karat=24,
        metal="gold",
    ),
    "GOLD_18K": AssetMeta(
        code="GOLD_18K",
        category="gold",
        name_ku="🪙 مسقاڵی زێڕ (عەیارە ١٨)",
        short_name_ku="زێڕی عەیارە ١٨",
        base_amount=1.0,
        unit_currency="IQD",
        unit_label_ku="مسقاڵ",
        seed_price=481000.0,
        symbol="دینار",
        karat=18,
        metal="gold",
    ),
    "GOLD_21K": AssetMeta(
        code="GOLD_21K",
        category="gold",
        name_ku="🪙 مسقاڵی زێڕ (عەیارە ٢١)",
        short_name_ku="زێڕی عەیارە ٢١",
        base_amount=1.0,
        unit_currency="IQD",
        unit_label_ku="مسقاڵ",
        seed_price=561000.0,
        symbol="دینار",
        karat=21,
        metal="gold",
    ),
    "GOLD_22K": AssetMeta(
        code="GOLD_22K",
        category="gold",
        name_ku="🪙 مسقاڵی زێڕ (عەیارە ٢٢)",
        short_name_ku="زێڕی عەیارە ٢٢",
        base_amount=1.0,
        unit_currency="IQD",
        unit_label_ku="مسقاڵ",
        seed_price=588000.0,
        symbol="دینار",
        karat=22,
        metal="gold",
    ),
    "GOLD_24K": AssetMeta(
        code="GOLD_24K",
        category="gold",
        name_ku="🪙 مسقاڵی زێڕ (عەیارە ٢٤)",
        short_name_ku="زێڕی عەیارە ٢٤",
        base_amount=1.0,
        unit_currency="IQD",
        unit_label_ku="مسقاڵ",
        seed_price=641000.0,
        symbol="دینار",
        karat=24,
        metal="gold",
    ),
    "XAG_OZ": AssetMeta(
        code="XAG_OZ",
        category="gold",
        name_ku="🥈 ئۆنسەی زیوی جیهانی (XAG)",
        short_name_ku="🥈 ئۆنسەی زیو",
        base_amount=1.0,
        unit_currency="USD",
        unit_label_ku="ئۆنسەی زیو",
        seed_price=31.0,
        symbol="$",
        metal="silver",
    ),
    "SILVER_GRAM": AssetMeta(
        code="SILVER_GRAM",
        category="gold",
        name_ku="🥈 ١ گرام زیوی عەیارە ٩٩٩",
        short_name_ku="🥈 ١ گرام زیو",
        base_amount=1.0,
        unit_currency="IQD",
        unit_label_ku="گرام زیو",
        seed_price=1650.0,
        symbol="دینار",
        metal="silver",
    ),
    "SILVER_MITHQAL": AssetMeta(
        code="SILVER_MITHQAL",
        category="gold",
        name_ku="🥈 مسقاڵێک زیو - ٥ گرام",
        short_name_ku="🥈 مسقاڵی زیو",
        base_amount=1.0,
        unit_currency="IQD",
        unit_label_ku="مسقاڵ زیو",
        seed_price=8250.0,
        symbol="دینار",
        metal="silver",
    ),
}

CITY_CODES: tuple[str, ...] = tuple(
    code for code, meta in ASSETS.items() if meta.category == "city"
)
CURRENCY_CODES: tuple[str, ...] = tuple(
    code for code, meta in ASSETS.items() if meta.category == "currency"
)
MAJOR_CURRENCY_CODES: tuple[str, ...] = tuple(
    code
    for code, meta in ASSETS.items()
    if meta.category == "currency" and meta.is_major
)
GOLD_CODES: tuple[str, ...] = tuple(
    code for code, meta in ASSETS.items() if meta.category == "gold"
)
PURE_GOLD_CODES: tuple[str, ...] = (
    "XAU_OZ",
    "GOLD_18K",
    "GOLD_21K",
    "GOLD_22K",
    "GOLD_24K",
)
SILVER_CODES: tuple[str, ...] = (
    "XAG_OZ",
    "SILVER_GRAM",
    "SILVER_MITHQAL",
)
LOCAL_GOLD_CODES: tuple[str, ...] = (
    "GOLD_18K",
    "GOLD_21K",
    "GOLD_22K",
    "GOLD_24K",
)


def parse_admin_ids(raw: str) -> set[int]:
    """Parse comma-separated Telegram admin user IDs from environment string."""
    result: set[int] = set()
    for part in raw.split(","):
        cleaned = part.strip()
        if cleaned.isdigit():
            result.add(int(cleaned))
    return result


@dataclass
class Settings:
    """Runtime settings loaded from environment variables."""

    bot_token: str = ""
    admin_ids: set[int] = field(default_factory=set)
    check_interval_seconds: int = 60
    max_alerts_per_user: int = 5
    gold_api_key: str = ""
    local_fx_api_url: str = ""
    local_fx_api_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    webhook_secret: str = ""
    cron_secret: str = ""
    webhook_base_url: str = ""
    database_path: str = "data/bot.db"
    timezone: str = "Asia/Baghdad"


def load_settings() -> Settings:
    """Load application settings from environment variables."""
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    admin_ids = parse_admin_ids(os.getenv("ADMIN_IDS", ""))

    try:
        check_interval = max(10, int(os.getenv("CHECK_INTERVAL_SECONDS", "60")))
    except ValueError:
        check_interval = 60

    try:
        max_alerts = max(1, int(os.getenv("MAX_ALERTS_PER_USER", "5")))
    except ValueError:
        max_alerts = 5

    gold_api_key = os.getenv("GOLD_API_KEY", "").strip()
    local_fx_api_url = os.getenv("LOCAL_FX_API_URL", "").strip()
    local_fx_api_key = os.getenv("LOCAL_FX_API_KEY", "").strip()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = (
        os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
        or "gemini-2.5-flash"
    )
    webhook_secret = os.getenv("WEBHOOK_SECRET", "").strip()
    cron_secret = os.getenv("CRON_SECRET", "").strip()

    vercel_url = (
        os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "").strip()
        or os.getenv("VERCEL_URL", "").strip()
    )
    if vercel_url and not vercel_url.startswith("http"):
        vercel_url = f"https://{vercel_url}"

    webhook_base_url = (
        os.getenv("WEBHOOK_BASE_URL", "").strip()
        or os.getenv("RENDER_EXTERNAL_URL", "").strip()
        or vercel_url
    )

    # On Vercel's read-only serverless filesystem, store SQLite in /tmp/bot.db
    is_vercel = bool(os.getenv("VERCEL", "").strip())
    raw_db_path = os.getenv("DATABASE_PATH", "").strip()
    if is_vercel:
        db_path = (
            raw_db_path
            if raw_db_path.startswith("/tmp/")
            else "/tmp/bot.db"
        )
    else:
        db_path = str(Path(raw_db_path or "data/bot.db"))

    return Settings(
        bot_token=bot_token,
        admin_ids=admin_ids,
        check_interval_seconds=check_interval,
        max_alerts_per_user=max_alerts,
        gold_api_key=gold_api_key,
        local_fx_api_url=local_fx_api_url,
        local_fx_api_key=local_fx_api_key,
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        webhook_secret=webhook_secret,
        cron_secret=cron_secret,
        webhook_base_url=webhook_base_url,
        database_path=db_path,
        timezone="Asia/Baghdad",
    )
