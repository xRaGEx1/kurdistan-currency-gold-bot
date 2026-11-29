"""Currency, Gold, and Silver Mithqal/Gram conversion engine and Smart Quick-Input parser."""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from bot.config import ASSETS
from bot.utils.text import (
    format_number,
    format_price,
    normalize_digits,
)

# Standard physical constants for Kurdistan / Iraq Gold & Silver Market
TROY_OUNCE_GRAMS: float = 31.1034768
MITHQAL_GRAMS: float = 5.0

KARAT_TO_CODE: dict[int, str] = {
    18: "GOLD_18K",
    21: "GOLD_21K",
    22: "GOLD_22K",
    24: "GOLD_24K",
}

# Mapping of currency unit tokens (Kurdish, Arabic, English, ISO, symbols) to asset_code
_CURRENCY_UNIT_ALIASES: dict[str, str] = {
    # USD
    "$": "USD_100",
    "usd": "USD_100",
    "us": "USD_100",
    "dollar": "USD_100",
    "dollars": "USD_100",
    "دۆلار": "USD_100",
    "دولار": "USD_100",
    "دۆلاری": "USD_100",
    "دۆلاری ئەمریکی": "USD_100",
    # EUR
    "€": "EUR_100",
    "eur": "EUR_100",
    "euro": "EUR_100",
    "euros": "EUR_100",
    "یۆرۆ": "EUR_100",
    "يۆرۆ": "EUR_100",
    "یورۆ": "EUR_100",
    "یورو": "EUR_100",
    # GBP
    "£": "GBP_100",
    "gbp": "GBP_100",
    "pound": "GBP_100",
    "pounds": "GBP_100",
    "پاوەند": "GBP_100",
    "پاوەن": "GBP_100",
    "پاوەندی": "GBP_100",
    "پاوەندی بەریتانی": "GBP_100",
    # TRY
    "₺": "TRY_100",
    "try": "TRY_100",
    "tl": "TRY_100",
    "lira": "TRY_100",
    "لیرە": "TRY_100",
    "ليرە": "TRY_100",
    "لیرەی": "TRY_100",
    "لیرەی تورکی": "TRY_100",
    # TOMAN
    "toman": "TOMAN_100K",
    "tmn": "TOMAN_100K",
    "irr": "TOMAN_100K",
    "تمەن": "TOMAN_100K",
    "تومەن": "TOMAN_100K",
    "تومان": "TOMAN_100K",
    "تمەنی": "TOMAN_100K",
    "تمەنی ئێرانی": "TOMAN_100K",
    # SAR
    "sar": "SAR_100",
    "riyal": "SAR_100",
    "ڕیاڵ": "SAR_100",
    "ریال": "SAR_100",
    "ڕیاڵی سعودی": "SAR_100",
    "ریالی سعودی": "SAR_100",
    "سعودی": "SAR_100",
    # AED
    "aed": "AED_100",
    "dirham": "AED_100",
    "درهەم": "AED_100",
    "درهم": "AED_100",
    "درهەمی ئیماراتی": "AED_100",
    "ئیماراتی": "AED_100",
    # JOD
    "jod": "JOD_100",
    "دیناری ئوردنی": "JOD_100",
    "ئوردنی": "JOD_100",
    "اردني": "JOD_100",
    # KWD
    "kwd": "KWD_100",
    "دیناری کوێتی": "KWD_100",
    "کوێتی": "KWD_100",
    "کوەیتی": "KWD_100",
    "كويتي": "KWD_100",
    # QAR
    "qar": "QAR_100",
    "ڕیاڵی قەتەری": "QAR_100",
    "ریالی قەتەری": "QAR_100",
    "قەتەری": "QAR_100",
    # SEK
    "sek": "SEK_100",
    "کرۆن": "SEK_100",
    "کرۆنی سویدی": "SEK_100",
    "سویدی": "SEK_100",
    # NOK
    "nok": "NOK_100",
    "کرۆنی نەرویجی": "NOK_100",
    "نەرویجی": "NOK_100",
    # CHF
    "chf": "CHF_100",
    "franc": "CHF_100",
    "فرانک": "CHF_100",
    "فرانکی سویسری": "CHF_100",
    "سویسری": "CHF_100",
    # CAD
    "cad": "CAD_100",
    "دۆلاری کەنەدی": "CAD_100",
    "کەنەدی": "CAD_100",
    # AUD
    "aud": "AUD_100",
    "دۆلاری ئوسترالی": "AUD_100",
    "ئوسترالی": "AUD_100",
    # SYP
    "syp": "SYP_1M",
    "لیرەی سووری": "SYP_1M",
    "لیرەی سوری": "SYP_1M",
    "سووری": "SYP_1M",
}


def calculate_mithqal_prices(
    xau_oz: float,
    usd_100: float,
    round_step: int = 250,
) -> dict[str, float]:
    """
    Calculate local Kurdistan Mithqal (5g) gold prices in IQD for 18K, 21K, 22K, and 24K
    based on the global spot gold ounce (in USD) and local USD_100 market rate (in IQD).
    """
    if xau_oz <= 0 or usd_100 <= 0:
        raise ValueError("xau_oz and usd_100 must be positive numbers.")

    usd_to_iqd = usd_100 / 100.0
    gram_24k_usd = xau_oz / TROY_OUNCE_GRAMS
    mithqal_24k_iqd = gram_24k_usd * MITHQAL_GRAMS * usd_to_iqd

    result: dict[str, float] = {}
    for karat, code in KARAT_TO_CODE.items():
        raw_iqd = mithqal_24k_iqd * (karat / 24.0)
        if round_step > 1:
            rounded = float(int(round(raw_iqd / round_step)) * round_step)
        else:
            rounded = float(round(raw_iqd))
        result[code] = rounded

    return result


def calculate_silver_prices(
    xag_oz: float,
    usd_100: float,
    round_step_gram: int = 25,
    round_step_mithqal: int = 100,
) -> dict[str, float]:
    """
    Calculate local Kurdistan Silver prices in IQD for 1 Gram (999 purity) and 1 Mithqal (5g)
    from global Silver Ounce (XAG_OZ in USD) and local parallel market USD_100 (in IQD).
    """
    if xag_oz <= 0 or usd_100 <= 0:
        raise ValueError("xag_oz and usd_100 must be positive numbers.")

    usd_to_iqd = usd_100 / 100.0
    gram_iqd_raw = (xag_oz / TROY_OUNCE_GRAMS) * usd_to_iqd
    mithqal_iqd_raw = gram_iqd_raw * MITHQAL_GRAMS

    gram_rounded = (
        float(int(round(gram_iqd_raw / round_step_gram)) * round_step_gram)
        if round_step_gram > 1
        else float(round(gram_iqd_raw))
    )
    mithqal_rounded = (
        float(
            int(round(mithqal_iqd_raw / round_step_mithqal))
            * round_step_mithqal
        )
        if round_step_mithqal > 1
        else float(round(mithqal_iqd_raw))
    )

    return {
        "SILVER_GRAM": max(25.0, gram_rounded),
        "SILVER_MITHQAL": max(100.0, mithqal_rounded),
    }


@dataclass
class ConversionResult:
    """Structured result of a currency, gold, or silver conversion."""

    asset_code: str
    input_amount: float
    input_unit_ku: str
    value_iqd: float
    value_usd: float
    rate_used_ku: str
    converted_foreign_amount: float | None = None
    extra_lines_ku: list[str] = field(default_factory=list)

    def format_message_ku(self) -> str:
        """Render the conversion result in natural Sorani Kurdish."""
        meta = ASSETS.get(self.asset_code)
        asset_title = meta.name_ku if meta else self.asset_code
        amount_str = format_number(self.input_amount, decimals=2)

        lines = [
            "🧮 <b>ئەنجامی حاسیبەی خێرا</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"📌 <b>جۆر:</b> {asset_title}",
            f"🔢 <b>بڕی داواکراو:</b> <code>{amount_str}</code> {self.input_unit_ku}",
            "━━━━━━━━━━━━━━━━━━━━",
            f"🇮🇶 <b>بەها بە دینار:</b> <code>{format_price(self.value_iqd, 'IQD')}</code>",
            f"🇺🇸 <b>بەها بە دۆلار:</b> <code>{format_price(self.value_usd, 'USD')}</code>",
        ]

        if self.extra_lines_ku:
            for extra in self.extra_lines_ku:
                lines.append(extra)

        lines.extend(
            [
                "━━━━━━━━━━━━━━━━━━━━",
                f"ℹ️ <i>نرخی هەژمارکراو: {self.rate_used_ku}</i>",
            ]
        )
        return "\n".join(lines)


def _get_effective_prices(prices: dict[str, float] | None) -> dict[str, float]:
    """Ensure all asset codes have a valid positive price, falling back to seed values."""
    effective: dict[str, float] = {}
    for code, meta in ASSETS.items():
        val = prices.get(code) if prices else None
        effective[code] = float(val) if (val and val > 0) else meta.seed_price
    return effective


def convert_currency(
    asset_code: str,
    amount: float,
    mode: str = "foreign_to_iqd",
    prices: dict[str, float] | None = None,
) -> ConversionResult:
    """
    Convert currency amounts between foreign currencies, IQD, and USD.
    """
    if amount <= 0:
        raise ValueError("Amount must be greater than zero.")
    code = asset_code.upper()
    if code not in ASSETS or ASSETS[code].category not in ("currency", "city"):
        raise ValueError(f"Unsupported currency asset code: {asset_code}")

    eff = _get_effective_prices(prices)
    meta = ASSETS[code]
    asset_rate_iqd = eff[code]  # IQD per meta.base_amount
    unit_iqd = asset_rate_iqd / meta.base_amount
    usd_100 = eff["USD_100"]
    one_usd_iqd = usd_100 / 100.0

    rate_used_ku = f"{meta.short_name_ku} = {format_price(asset_rate_iqd, 'IQD')}"

    if mode == "iqd_to_foreign":
        value_iqd = amount
        value_usd = amount / one_usd_iqd
        foreign_val = amount / unit_iqd
        extra = [
            f"💱 <b>بەها بە {meta.unit_label_ku}:</b> <code>{format_number(foreign_val, decimals=2)} {meta.unit_label_ku}</code>"
        ]
        return ConversionResult(
            asset_code=code,
            input_amount=amount,
            input_unit_ku="دیناری عێراقی",
            value_iqd=value_iqd,
            value_usd=value_usd,
            rate_used_ku=rate_used_ku,
            converted_foreign_amount=foreign_val,
            extra_lines_ku=extra,
        )

    value_iqd = amount * unit_iqd
    value_usd = value_iqd / one_usd_iqd
    return ConversionResult(
        asset_code=code,
        input_amount=amount,
        input_unit_ku=meta.unit_label_ku,
        value_iqd=value_iqd,
        value_usd=value_usd,
        rate_used_ku=rate_used_ku,
        converted_foreign_amount=amount,
    )


def convert_gold(
    asset_code: str,
    amount: float,
    unit: str = "mithqal",
    prices: dict[str, float] | None = None,
) -> ConversionResult:
    """
    Convert gold or silver amount (in mithqal, gram, or ounce) to IQD and USD.
    """
    if amount <= 0:
        raise ValueError("Amount must be greater than zero.")
    code = asset_code.upper()
    if code not in ASSETS or ASSETS[code].category != "gold":
        raise ValueError(f"Unsupported precious metal asset code: {asset_code}")

    eff = _get_effective_prices(prices)
    meta = ASSETS[code]
    usd_100 = eff["USD_100"]
    one_usd_iqd = usd_100 / 100.0

    unit_norm = unit.lower().strip()
    if unit_norm not in ("mithqal", "gram", "ounce"):
        raise ValueError(f"Unsupported precious metal unit: {unit}")

    # Global Ounce assets (XAU_OZ or XAG_OZ)
    if code in ("XAU_OZ", "XAG_OZ"):
        oz_usd = eff[code]
        if unit_norm == "ounce":
            ounces = amount
            grams = amount * TROY_OUNCE_GRAMS
            input_unit_ku = "ئۆنسە"
        elif unit_norm == "mithqal":
            grams = amount * MITHQAL_GRAMS
            ounces = grams / TROY_OUNCE_GRAMS
            input_unit_ku = "مسقاڵ (٥ گرام)"
        else:
            grams = amount
            ounces = amount / TROY_OUNCE_GRAMS
            input_unit_ku = "گرام"

        mithqals = grams / MITHQAL_GRAMS
        value_usd = ounces * oz_usd
        value_iqd = value_usd * one_usd_iqd
        rate_used_ku = (
            f"١ ئۆنسە = {format_price(oz_usd, 'USD')} | ١٠٠$ = {format_price(usd_100, 'IQD')}"
        )
        extra = [
            f"⚖️ <b>کێش بە گرام:</b> <code>{format_number(grams, decimals=2)} گرام</code> "
            f"(<code>{format_number(mithqals, decimals=2)} مسقاڵ</code>)"
        ]
        return ConversionResult(
            asset_code=code,
            input_amount=amount,
            input_unit_ku=input_unit_ku,
            value_iqd=value_iqd,
            value_usd=value_usd,
            rate_used_ku=rate_used_ku,
            extra_lines_ku=extra,
        )

    # Local Silver (SILVER_GRAM, SILVER_MITHQAL)
    if code in ("SILVER_GRAM", "SILVER_MITHQAL"):
        gram_iqd = eff["SILVER_GRAM"]
        mithqal_iqd = eff["SILVER_MITHQAL"]
        if unit_norm == "mithqal":
            mithqals = amount
            grams = amount * MITHQAL_GRAMS
            value_iqd = amount * mithqal_iqd
            input_unit_ku = "مسقاڵ زیو (٥ گرام)"
        elif unit_norm == "gram":
            grams = amount
            mithqals = amount / MITHQAL_GRAMS
            value_iqd = amount * gram_iqd
            input_unit_ku = "گرام زیو"
        else:
            grams = amount * TROY_OUNCE_GRAMS
            mithqals = grams / MITHQAL_GRAMS
            value_iqd = grams * gram_iqd
            input_unit_ku = "ئۆنسە زیو"

        value_usd = value_iqd / one_usd_iqd
        rate_used_ku = (
            f"١ گرام زیو = {format_price(gram_iqd, 'IQD')} | "
            f"١ مسقاڵ زیو = {format_price(mithqal_iqd, 'IQD')}"
        )
        extra = [
            f"⚖️ <b>کێش:</b> <code>{format_number(grams, decimals=2)} گرام</code> "
            f"(<code>{format_number(mithqals, decimals=2)} مسقاڵ</code>)"
        ]
        return ConversionResult(
            asset_code=code,
            input_amount=amount,
            input_unit_ku=input_unit_ku,
            value_iqd=value_iqd,
            value_usd=value_usd,
            rate_used_ku=rate_used_ku,
            extra_lines_ku=extra,
        )

    # Local Mithqal Gold (GOLD_18K, GOLD_21K, GOLD_22K, GOLD_24K)
    mithqal_iqd = eff[code]
    gram_iqd = mithqal_iqd / MITHQAL_GRAMS

    if unit_norm == "mithqal":
        mithqals = amount
        grams = amount * MITHQAL_GRAMS
        value_iqd = amount * mithqal_iqd
        input_unit_ku = "مسقاڵ"
        extra = [
            f"⚖️ <b>کێش بە گرام:</b> <code>{format_number(grams, decimals=2)} گرام</code>",
            f"🏷 <b>نرخی یەک گرام:</b> <code>{format_price(gram_iqd, 'IQD')}</code>",
        ]
    elif unit_norm == "gram":
        grams = amount
        mithqals = amount / MITHQAL_GRAMS
        value_iqd = amount * gram_iqd
        input_unit_ku = "گرام"
        extra = [
            f"⚖️ <b>کێش بە مسقاڵ:</b> <code>{format_number(mithqals, decimals=2)} مسقاڵ</code>",
            f"🏷 <b>نرخی یەک گرام:</b> <code>{format_price(gram_iqd, 'IQD')}</code>",
        ]
    else:  # ounce
        grams = amount * TROY_OUNCE_GRAMS
        mithqals = grams / MITHQAL_GRAMS
        value_iqd = grams * gram_iqd
        input_unit_ku = "ئۆنسە"
        extra = [
            f"⚖️ <b>کێش بە مسقاڵ:</b> <code>{format_number(mithqals, decimals=2)} مسقاڵ</code>"
        ]

    value_usd = value_iqd / one_usd_iqd
    rate_used_ku = f"١ مسقاڵ {meta.short_name_ku} = {format_price(mithqal_iqd, 'IQD')}"

    return ConversionResult(
        asset_code=code,
        input_amount=amount,
        input_unit_ku=input_unit_ku,
        value_iqd=value_iqd,
        value_usd=value_usd,
        rate_used_ku=rate_used_ku,
        extra_lines_ku=extra,
    )


@dataclass(frozen=True)
class QuickCalcIntent:
    """Parsed intent from a smart quick-input text message."""

    kind: str  # 'currency' | 'gold'
    asset_code: str
    amount: float
    unit_or_mode: str  # 'foreign_to_iqd' | 'iqd_to_foreign' | 'mithqal' | 'gram' | 'ounce'


def parse_quick_input(text: str) -> QuickCalcIntent | None:
    """
    Parse free-form user message into a QuickCalcIntent across all 16 currencies, gold karats, and silver.
    """
    if not text or len(text) > 120:
        return None
    normalized = normalize_digits(text).strip().lower()
    if not normalized or normalized.startswith("/"):
        return None

    cleaned = re.sub(r"(?<=\d),(?=\d{3}\b)", "", normalized)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # 0. Check for Silver patterns (e.g., "100 گرام زیو", "10 مسقاڵ زیو", "2 ئۆنسە زیو", "50g silver", "5 xag")
    silver_match = re.match(
        r"^(\d+(?:\.\d+)?)\s*"
        r"(ئۆنسە|ئونسە|ئۆنس|oz|ounce|ounces|مسقاڵ|مسقال|موسقاڵ|mithqal|misqal|گرام|غرام|gram|grams|gr|g)?\s*"
        r"(?:زیو|زيو|زیوی|فضة|silver|xag)$",
        cleaned,
    )
    if silver_match:
        amt = float(silver_match.group(1))
        unit_tok = silver_match.group(2) or ""
        if amt > 0:
            if unit_tok in ("ئۆنسە", "ئونسە", "ئۆنس", "oz", "ounce", "ounces") or cleaned.endswith("xag"):
                return QuickCalcIntent("gold", "XAG_OZ", amt, "ounce")
            if unit_tok in ("مسقاڵ", "مسقال", "موسقاڵ", "mithqal", "misqal"):
                return QuickCalcIntent("gold", "SILVER_MITHQAL", amt, "mithqal")
            return QuickCalcIntent("gold", "SILVER_GRAM", amt, "gram")

    # 1. Check for Gold patterns
    oz_match = re.match(
        r"^(\d+(?:\.\d+)?)\s*(oz|ounce|ounces|xau|ئۆنسە|ئونسە|ئۆنس)(?:\s*(?:زێڕ|زێر|gold))?$",
        cleaned,
    )
    if oz_match:
        amt = float(oz_match.group(1))
        if amt > 0:
            return QuickCalcIntent("gold", "XAU_OZ", amt, "ounce")

    # Pattern A: "<amount> [unit] [karat]" e.g. "2.5 21k", "5 مسقاڵ 21", "10 گرام زێڕی عەیارە 18"
    gold_pattern_a = re.match(
        r"^(\d+(?:\.\d+)?)\s*"
        r"(مسقاڵ|مسقال|موسقاڵ|mithqal|misqal|m|گرام|غرام|gram|grams|gr|g)?\s*"
        r"(?:زێڕی|زێری|زێڕ|زێر|زیر|ئاڵتوون|gold)?\s*"
        r"(?:عەیارە|عەیار|عيار|عیار|karat|k)?\s*"
        r"(18|21|22|24)\s*k?$",
        cleaned,
    )
    if gold_pattern_a:
        amt = float(gold_pattern_a.group(1))
        unit_token = gold_pattern_a.group(2) or ""
        karat = int(gold_pattern_a.group(3))
        if amt > 0 and karat in KARAT_TO_CODE:
            unit = (
                "gram"
                if unit_token in ("گرام", "غرام", "gram", "grams", "gr", "g")
                else "mithqal"
            )
            return QuickCalcIntent("gold", KARAT_TO_CODE[karat], amt, unit)

    # Pattern B: "<karat>k <amount> [unit]" e.g. "21k 2.5", "عەیارە 21 5 مسقاڵ"
    gold_pattern_b = re.match(
        r"^(?:زێڕی\s*)?(?:عەیارە|عەیار|عيار|عیار|karat)?\s*(18|21|22|24)\s*k?\s+"
        r"(\d+(?:\.\d+)?)\s*"
        r"(مسقاڵ|مسقال|موسقاڵ|mithqal|misqal|گرام|غرام|gram|grams|gr|g)?$",
        cleaned,
    )
    if gold_pattern_b:
        karat = int(gold_pattern_b.group(1))
        amt = float(gold_pattern_b.group(2))
        unit_token = gold_pattern_b.group(3) or ""
        if amt > 0 and karat in KARAT_TO_CODE:
            unit = (
                "gram"
                if unit_token in ("گرام", "غرام", "gram", "grams", "gr", "g")
                else "mithqal"
            )
            return QuickCalcIntent("gold", KARAT_TO_CODE[karat], amt, unit)

    # Pattern C: "<amount> مسقاڵ [زێڕ]" without explicit karat -> defaults to 21K
    gold_default_match = re.match(
        r"^(\d+(?:\.\d+)?)\s*(مسقاڵ|مسقال|موسقاڵ|mithqal|misqal)(?:\s*(?:زێڕ|زێر|gold))?$",
        cleaned,
    )
    if gold_default_match:
        amt = float(gold_default_match.group(1))
        if amt > 0:
            return QuickCalcIntent("gold", "GOLD_21K", amt, "mithqal")

    # 2. Check for Currency patterns
    curr_match = re.match(
        r"^(?:(\$)\s*)?(\d+(?:\.\d+)?)\s*(k|m|هەزار|هزار|ملیۆن|مليون)?\s*(.+)?$",
        cleaned,
    )
    if not curr_match:
        return None

    leading_dollar = curr_match.group(1)
    raw_num = float(curr_match.group(2))
    mult_token = (curr_match.group(3) or "").strip()
    unit_part = (curr_match.group(4) or "").strip()

    if raw_num <= 0:
        return None

    multiplier = 1.0
    if mult_token in ("k", "هەزار", "هزار"):
        multiplier = 1000.0
    elif mult_token in ("m", "ملیۆن", "مليون"):
        multiplier = 1_000_000.0

    amount = raw_num * multiplier

    if leading_dollar and not unit_part:
        return QuickCalcIntent("currency", "USD_100", amount, "foreign_to_iqd")

    if not unit_part:
        return None

    # Special Kurdish market slang: "وەرەقە" / "گەڵا" = $100 bill
    if unit_part in ("وەرەقە", "وەرقە", "ورقە", "گەڵا", "گەلا", "waraqa"):
        return QuickCalcIntent(
            "currency", "USD_100", amount * 100.0, "foreign_to_iqd"
        )

    # IQD -> USD conversion
    if unit_part in (
        "iqd",
        "dnr",
        "dinar",
        "dinars",
        "دینار",
        "دينار",
        "دیناری",
        "دیناری عێراقی",
    ):
        return QuickCalcIntent("currency", "USD_100", amount, "iqd_to_foreign")

    # Lookup across all 16 supported currencies
    mapped_code = _CURRENCY_UNIT_ALIASES.get(unit_part)
    if mapped_code:
        return QuickCalcIntent(
            "currency", mapped_code, amount, "foreign_to_iqd"
        )

    return None


def parse_and_calculate(
    text: str, prices: dict[str, float] | None = None
) -> ConversionResult | None:
    """Parse free-form user message and return calculated ConversionResult if matched."""
    intent = parse_quick_input(text)
    if intent is None:
        return None

    if intent.kind == "currency":
        return convert_currency(
            asset_code=intent.asset_code,
            amount=intent.amount,
            mode=intent.unit_or_mode,
            prices=prices,
        )
    return convert_gold(
        asset_code=intent.asset_code,
        amount=intent.amount,
        unit=intent.unit_or_mode,
        prices=prices,
    )
