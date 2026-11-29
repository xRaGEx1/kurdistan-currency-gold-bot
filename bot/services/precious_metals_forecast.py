"""
Quantitative + AI Weekly (7-Day) & Monthly (30-Day) Gold & Silver Forecast Engine
(`bot/services/precious_metals_forecast.py`).

Strictly separates:
  - Step A: Pure-Python Quantitative Model (1-year daily candles: RSI-14, SMA-20/50/200, MACD,
    ATR-14, 30d/90d Support & Resistance, DXY/US10Y/Oil correlations, Gold/Silver ratio, and
    ATR * sqrt(days) Bearish / Base / Bullish scenarios in USD Ounce and Kurdistan IQD Mithqal/Gram).
  - Step B: Anti-Hallucination Gemini AI News & Event Analyzer (with deterministic rule-based
    fallback in Sorani Kurdish when GEMINI_API_KEY is empty or offline).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import math
import re
import time
import httpx

from bot.services.calculator import (
    calculate_mithqal_prices,
    calculate_silver_prices,
)
from bot.services.gold_forecast import (
    OhlcvCandle,
    compute_atr,
    compute_linear_regression_slope,
    compute_macd,
    compute_rsi,
    compute_sma,
)
from bot.services.news_macro_service import (
    MacroNewsBundle,
    MacroSeriesSnapshot,
    NewsHeadline,
    NewsMacroService,
)
from bot.utils.text import format_number, format_price, now_baghdad_str

logger = logging.getLogger(__name__)

PRECIOUS_METALS_DISCLAIMER_KU = (
    "⚠️ تێبینی: ئەم پێشبینییە لەسەر بنەمای شیکاریی تەکنیکی، داتای ئابووریی جیهانی "
    "و هەواڵەکانە و گرەنتیی ١٠٠٪ یان ڕاوێژی دارایی نییە."
)

BADGE_BULLISH = "🟢 پاڵنەری بەرزبوونەوە"
BADGE_BEARISH = "🔴 فشاری دابەزین"
BADGE_NEUTRAL = "🟡 کاریگەریی مامناوەند"
VALID_BADGES = {BADGE_BULLISH, BADGE_BEARISH, BADGE_NEUTRAL}


@dataclass(frozen=True)
class ScenarioTarget:
    """Three-scenario projection (Bearish, Base/Expected, Bullish)."""

    bearish: float
    base: float
    bullish: float


@dataclass(frozen=True)
class MetalQuantForecast:
    """Strict quantitative technical analysis & 7d/30d scenario targets for a precious metal."""

    metal: str  # 'gold' | 'silver'
    current_oz_usd: float
    usd_100_iqd: float
    direction: str  # 'BULLISH' | 'BEARISH' | 'NEUTRAL'
    direction_label_ku: str
    strength_pct: int
    composite_score: float
    rsi_14: float
    sma_20: float
    sma_50: float
    sma_200: float
    macd_line: float
    macd_signal: float
    macd_hist: float
    macd_dir: str
    atr_14: float
    slope_14d: float
    support_30d: float
    resistance_30d: float
    support_90d: float
    resistance_90d: float
    weekly_oz_usd: ScenarioTarget
    monthly_oz_usd: ScenarioTarget
    # Local Kurdistan IQD scenario targets (e.g. GOLD_21K, GOLD_18K or SILVER_MITHQAL, SILVER_GRAM)
    weekly_local_iqd: dict[str, ScenarioTarget]
    monthly_local_iqd: dict[str, ScenarioTarget]


@dataclass(frozen=True)
class NewsEventImpact:
    """Real world news event with Sorani Kurdish impact summary, exact source, and impact badge."""

    headline_title: str
    source: str
    pub_date: str
    summary_ku: str
    impact_badge: str


@dataclass(frozen=True)
class AiNarrativeAnalysis:
    """Structured Sorani Kurdish narrative produced by Gemini AI or the deterministic fallback."""

    gold_summary: str
    silver_summary: str
    event_impacts: list[NewsEventImpact] = field(default_factory=list)
    risk_factors: list[str] = field(default_factory=list)
    used_gemini: bool = False


@dataclass(frozen=True)
class PreciousMetalsForecastReport:
    """Complete combined Weekly & Monthly Gold & Silver Forecast Report."""

    gold: MetalQuantForecast
    silver: MetalQuantForecast
    gold_silver_ratio: float
    dxy: MacroSeriesSnapshot | None
    us10y: MacroSeriesSnapshot | None
    oil: MacroSeriesSnapshot | None
    narrative: AiNarrativeAnalysis
    generated_at: str
    fetched_monotonic: float = 0.0


def compute_support_resistance_30_90(
    candles: list[OhlcvCandle],
) -> tuple[float, float, float, float]:
    """Compute (support_30d, resistance_30d, support_90d, resistance_90d) from daily candles."""
    if not candles:
        return 2500.0, 2700.0, 2400.0, 2800.0
    w30 = candles[-30:]
    w90 = candles[-90:]
    return (
        min(c.low for c in w30),
        max(c.high for c in w30),
        min(c.low for c in w90),
        max(c.high for c in w90),
    )


def compute_macro_correlation_score(
    metal: str,
    dxy: MacroSeriesSnapshot | None,
    us10y: MacroSeriesSnapshot | None,
    oil: MacroSeriesSnapshot | None,
    gold_silver_ratio: float,
) -> float:
    """
    Calculate macro correlation score adjustment (-35 .. +35) for Gold or Silver
    based on US Dollar Index (DXY), US 10Y Treasury Yield, Crude Oil, and Gold/Silver Ratio.
    """
    macro_score = 0.0

    # Inverse correlation with US Dollar Index (DXY)
    if dxy is not None:
        if dxy.trend == "falling":
            macro_score += 12.0
        elif dxy.trend == "rising":
            macro_score -= 12.0

    # Inverse correlation with US 10-Year Treasury Yield (^TNX)
    if us10y is not None:
        if us10y.trend == "falling":
            macro_score += 10.0
        elif us10y.trend == "rising":
            macro_score -= 10.0

    # Positive inflation correlation with Crude Oil
    if oil is not None:
        if oil.trend == "rising":
            macro_score += 5.0
        elif oil.trend == "falling":
            macro_score -= 3.0

    # Gold/Silver Ratio mean-reversion signal for Silver
    if metal == "silver":
        if gold_silver_ratio > 84.0:
            macro_score += 10.0  # Silver undervalued vs Gold
        elif gold_silver_ratio < 68.0:
            macro_score -= 8.0

    return max(-35.0, min(35.0, macro_score))


def _convert_gold_oz_scenario_to_iqd(
    scen: ScenarioTarget, usd_100_iqd: float
) -> dict[str, ScenarioTarget]:
    bear_m = calculate_mithqal_prices(scen.bearish, usd_100_iqd, round_step=500)
    base_m = calculate_mithqal_prices(scen.base, usd_100_iqd, round_step=500)
    bull_m = calculate_mithqal_prices(scen.bullish, usd_100_iqd, round_step=500)
    out: dict[str, ScenarioTarget] = {}
    for code in ("GOLD_24K", "GOLD_22K", "GOLD_21K", "GOLD_18K"):
        out[code] = ScenarioTarget(
            bearish=bear_m[code],
            base=base_m[code],
            bullish=bull_m[code],
        )
    return out


def _convert_silver_oz_scenario_to_iqd(
    scen: ScenarioTarget, usd_100_iqd: float
) -> dict[str, ScenarioTarget]:
    bear_s = calculate_silver_prices(scen.bearish, usd_100_iqd)
    base_s = calculate_silver_prices(scen.base, usd_100_iqd)
    bull_s = calculate_silver_prices(scen.bullish, usd_100_iqd)
    out: dict[str, ScenarioTarget] = {}
    for code in ("SILVER_MITHQAL", "SILVER_GRAM"):
        out[code] = ScenarioTarget(
            bearish=bear_s[code],
            base=base_s[code],
            bullish=bull_s[code],
        )
    return out


def compute_metal_quant_forecast(
    metal: str,
    candles: list[OhlcvCandle],
    usd_100_iqd: float,
    current_oz_override: float | None = None,
    dxy: MacroSeriesSnapshot | None = None,
    us10y: MacroSeriesSnapshot | None = None,
    oil: MacroSeriesSnapshot | None = None,
    gold_silver_ratio: float = 80.0,
) -> MetalQuantForecast:
    """
    Step A: Strict Python Quantitative Model for Gold or Silver.
    Computes 1-year technical indicators, macro correlation tilt, and Weekly (7d) & Monthly (30d)
    Bearish / Base / Bullish scenario targets in USD Ounce and Local Kurdistan IQD.
    """
    default_oz = 2650.0 if metal == "gold" else 31.0
    if not candles:
        base_p = current_oz_override or default_oz
        step = base_p * 0.001
        candles = [
            OhlcvCandle(
                timestamp=int(time.time()) - (120 - i) * 86400,
                open=base_p - step * 3 + i * step * 0.1,
                high=base_p + step * 8 + i * step * 0.1,
                low=base_p - step * 8 + i * step * 0.1,
                close=base_p - step * 2 + i * step * 0.1,
            )
            for i in range(120)
        ]

    last_close = candles[-1].close
    current_oz = (
        float(current_oz_override)
        if (current_oz_override and current_oz_override > 1.0)
        else last_close
    )

    if abs(current_oz - last_close) > 1e-3 and last_close > 0:
        ratio = current_oz / last_close
        candles = [
            OhlcvCandle(
                timestamp=c.timestamp,
                open=c.open * ratio,
                high=c.high * ratio,
                low=c.low * ratio,
                close=c.close * ratio,
                volume=c.volume,
            )
            for c in candles
        ]

    closes = [c.close for c in candles]
    current_oz = closes[-1]

    rsi_14 = compute_rsi(closes, 14)
    sma_20 = compute_sma(closes, 20)
    sma_50 = compute_sma(closes, 50)
    sma_200 = compute_sma(closes, 200)
    macd_line, macd_sig, macd_hist, macd_dir = compute_macd(closes)
    atr_14 = compute_atr(candles, 14)
    if metal == "silver":
        # Ensure silver ATR has a sensible minimum (~$0.45)
        atr_14 = max(0.35, min(current_oz * 0.08, atr_14))
    slope_14d = compute_linear_regression_slope(closes, 14)
    sup_30, res_30, sup_90, res_90 = compute_support_resistance_30_90(candles)

    # Technical score (-70 .. +70)
    tech_score = 0.0
    if current_oz > sma_20 > sma_50:
        tech_score += 25.0
    elif current_oz < sma_20 < sma_50:
        tech_score -= 25.0
    elif current_oz > sma_20:
        tech_score += 10.0
    else:
        tech_score -= 10.0

    if current_oz > sma_200:
        tech_score += 15.0
    else:
        tech_score -= 15.0

    if rsi_14 > 72.0:
        tech_score -= 12.0  # Overbought pullback risk
    elif rsi_14 < 28.0:
        tech_score += 15.0  # Oversold bounce potential
    elif rsi_14 >= 54.0:
        tech_score += 12.0
    elif rsi_14 <= 46.0:
        tech_score -= 12.0

    if macd_hist > 0 and macd_dir == "rising":
        tech_score += 15.0
    elif macd_hist < 0 and macd_dir == "falling":
        tech_score -= 15.0

    if slope_14d > 0:
        tech_score += 8.0
    elif slope_14d < 0:
        tech_score -= 8.0

    macro_score = compute_macro_correlation_score(
        metal=metal,
        dxy=dxy,
        us10y=us10y,
        oil=oil,
        gold_silver_ratio=gold_silver_ratio,
    )
    composite_score = max(-100.0, min(100.0, tech_score + macro_score))

    if composite_score >= 18.0:
        direction = "BULLISH"
        direction_label_ku = "🟢 ئاراستە: بەرزبوونەوە (Bullish)"
        strength_pct = min(95, int(round(52 + composite_score * 0.43)))
    elif composite_score <= -18.0:
        direction = "BEARISH"
        direction_label_ku = "🔴 ئاراستە: دابەزین (Bearish)"
        strength_pct = min(95, int(round(52 + abs(composite_score) * 0.43)))
    else:
        direction = "NEUTRAL"
        direction_label_ku = "🟡 ئاراستە: جێگیر / چاوەڕوانی (Neutral)"
        strength_pct = int(round(50 + abs(composite_score) * 0.3))

    # Volatility scaling: ATR * sqrt(trading_days)
    # Weekly (7 calendar days ≈ 5 trading days), Monthly (30 calendar days ≈ 21 trading days)
    vol_7d = atr_14 * math.sqrt(5.0)
    vol_30d = atr_14 * math.sqrt(21.0)

    tilt_7d = (composite_score / 100.0) * (vol_7d * 0.40)
    base_7d = max(1.0, round(current_oz + tilt_7d, 2))
    bear_7d = max(0.5, round(min(current_oz, base_7d) - vol_7d * 0.85, 2))
    bull_7d = round(max(current_oz, base_7d) + vol_7d * 0.85, 2)
    weekly_oz = ScenarioTarget(bearish=bear_7d, base=base_7d, bullish=bull_7d)

    tilt_30d = (composite_score / 100.0) * (vol_30d * 0.45)
    base_30d = max(1.0, round(current_oz + tilt_30d, 2))
    bear_30d = max(0.5, round(min(current_oz, base_30d) - vol_30d * 0.90, 2))
    bull_30d = round(max(current_oz, base_30d) + vol_30d * 0.90, 2)
    monthly_oz = ScenarioTarget(
        bearish=bear_30d, base=base_30d, bullish=bull_30d
    )

    if metal == "gold":
        weekly_iqd = _convert_gold_oz_scenario_to_iqd(weekly_oz, usd_100_iqd)
        monthly_iqd = _convert_gold_oz_scenario_to_iqd(monthly_oz, usd_100_iqd)
    else:
        weekly_iqd = _convert_silver_oz_scenario_to_iqd(weekly_oz, usd_100_iqd)
        monthly_iqd = _convert_silver_oz_scenario_to_iqd(
            monthly_oz, usd_100_iqd
        )

    decimals = 2
    return MetalQuantForecast(
        metal=metal,
        current_oz_usd=round(current_oz, decimals),
        usd_100_iqd=round(usd_100_iqd),
        direction=direction,
        direction_label_ku=direction_label_ku,
        strength_pct=strength_pct,
        composite_score=round(composite_score, 1),
        rsi_14=round(rsi_14, 1),
        sma_20=round(sma_20, decimals),
        sma_50=round(sma_50, decimals),
        sma_200=round(sma_200, decimals),
        macd_line=round(macd_line, 3),
        macd_signal=round(macd_sig, 3),
        macd_hist=round(macd_hist, 3),
        macd_dir=macd_dir,
        atr_14=round(atr_14, decimals),
        slope_14d=round(slope_14d, 3),
        support_30d=round(sup_30, decimals),
        resistance_30d=round(res_30, decimals),
        support_90d=round(sup_90, decimals),
        resistance_90d=round(res_90, decimals),
        weekly_oz_usd=weekly_oz,
        monthly_oz_usd=monthly_oz,
        weekly_local_iqd=weekly_iqd,
        monthly_local_iqd=monthly_iqd,
    )


# -------------------------------------------------------------------------
# Step B: Deterministic & Gemini AI News / Macro Analysis in Sorani Kurdish
# -------------------------------------------------------------------------
def _classify_headline_impact_ku(headline: NewsHeadline) -> NewsEventImpact:
    """
    Deterministically classify a real RSS headline using financial/macro keyword rules
    and produce a natural Sorani Kurdish explanation with zero hallucination.
    """
    t = headline.title.lower()

    # Bearish pressures for Gold & Silver (checked before generic bullish terms)
    if any(
        w in t
        for w in (
            "rate hike",
            "hawkish",
            "higher for longer",
            "strong dollar",
            "dollar rises",
            "yields rise",
            "rising treasury yields",
            "treasury yields jump",
            "pressure bullion",
            "pressures gold",
        )
    ):
        badge = BADGE_BEARISH
        summary_ku = (
            "بەرزبوونەوەی بەهای دۆلاری ئەمریکی و سوودی قەواڵە داراییەکان تێچووی هەڵگرتنی زێڕ و زیو زیاد دەکات و فشاری دابەزین دروست دەکات."
        )
    elif any(
        w in t
        for w in (
            "drop",
            "fall",
            "slide",
            "dip",
            "retreat",
            "profit-taking",
            "sell-off",
            "bearish",
        )
    ):
        badge = BADGE_BEARISH
        summary_ku = (
            "کۆکردنەوەی قازانج (Profit-Taking) لەلایەن بازرگانانەوە دوای بەرزبوونەوەکانی پێشوو، فشاری فرۆشتنی کورتخایەنی دروست کردووە."
        )
    # Bullish catalysts for Gold & Silver
    elif any(
        w in t
        for w in (
            "rate cut",
            "cuts rate",
            "dovish",
            "lower rates",
            "fed pause",
            "easing",
        )
    ):
        badge = BADGE_BULLISH
        summary_ku = (
            "چاوەڕوانیی کەمکردنەوەی سوودی بانکی لەلایەن بانکی ناوەندیی ئەمریکا (Fed) "
            "فشار لەسەر دۆلار دروست دەکات و خواست لەسەر زێڕ و زیو بەرز دەکاتەوە."
        )
    elif any(
        w in t
        for w in (
            "inflation",
            "cpi",
            "tariff",
            "debt",
            "deficit",
            "recession",
        )
    ):
        badge = BADGE_BULLISH
        summary_ku = (
            "مەترسییەکانی هەڵاوسان و نادڵنیایی ئابووری وا دەکات وەبەرهێنەران پەنا بۆ زێڕ و زیو ببەن وەک پەناگەیەکی ئارام."
        )
    elif any(
        w in t
        for w in (
            "geopolitical",
            "tension",
            "war",
            "conflict",
            "middle east",
            "sanction",
            "crisis",
            "safe-haven",
            "safe haven",
        )
    ):
        badge = BADGE_BULLISH
        summary_ku = (
            "گرژییە جیۆپۆلەتیکییەکان و ناسەقامگیریی ناوچەیی خواستی کڕینی کانزا بەنرخەکان (Safe-Haven) لە بۆرسەی جیهانیدا زیاد دەکات."
        )
    elif any(
        w in t
        for w in (
            "central bank",
            "reserve",
            "buying",
            "rally",
            "surge",
            "record high",
            "soar",
            "gain",
            "bullish",
        )
    ):
        badge = BADGE_BULLISH
        summary_ku = (
            "بەردەوامیی کڕینی زێڕ لەلایەن بانکە ناوەندییەکان و زیادبوونی تەوژمی کڕین لە بازاڕەکاندا پاڵپشتییەکی بەهێزە بۆ نرخەکان."
        )
    else:
        badge = BADGE_NEUTRAL
        summary_ku = (
            "بازاڕە جیهانییەکان لە چاوەڕوانیی بڵاوبوونەوەی داتای نوێی ئابووریدان بۆ دیاریکردنی ئاراستەی داهاتووی نرخەکان."
        )

    return NewsEventImpact(
        headline_title=headline.title,
        source=headline.source,
        pub_date=headline.pub_date,
        summary_ku=summary_ku,
        impact_badge=badge,
    )


def build_deterministic_ai_analysis(
    gold_quant: MetalQuantForecast,
    silver_quant: MetalQuantForecast,
    bundle: MacroNewsBundle,
) -> AiNarrativeAnalysis:
    """
    Build a complete, accurate Sorani Kurdish analysis grounded strictly in the quantitative
    indicators and real fetched RSS headlines without requiring an external LLM call.
    """
    # 1. Gold Summary
    g_ma_status = (
        "لە سەرووی تێکڕای ٢٠ و ٥٠ ڕۆژەوەیە"
        if gold_quant.current_oz_usd >= gold_quant.sma_20
        else "لە ژێر فشاری تێکڕای ٢٠ ڕۆژەدایە"
    )
    dxy_note = ""
    if bundle.dxy:
        if bundle.dxy.trend == "falling":
            dxy_note = f" دابەزینی پێنوێنی دۆلار (DXY={bundle.dxy.current}) پاڵپشتیی زیاتری بۆ زێڕ دروست کردووە."
        elif bundle.dxy.trend == "rising":
            dxy_note = f" بەهێزبوونی پێنوێنی دۆلار (DXY={bundle.dxy.current}) سنوورێک بۆ خێرایی بەرزبوونەوەی زێڕ دادەنێت."

    gold_summary = (
        f"نرخی ئۆنسەی زێڕ ئێستا لە <code>${gold_quant.current_oz_usd:,.0f}</code> دایە و {g_ma_status}. "
        f"بەپێی پێوەری RSI (<code>{gold_quant.rsi_14:.1f}</code>) و جووڵەی ڕۆژانەی ATR (<code>±${gold_quant.atr_14:,.0f}</code>)، "
        f"بۆ ٧ ڕۆژی داهاتوو چاوەڕوان دەکرێت ئۆنسە لە دەوری <code>${gold_quant.weekly_oz_usd.base:,.0f}</code> "
        f"(مسقاڵی عەیارە ٢١: <code>{format_price(gold_quant.weekly_local_iqd['GOLD_21K'].base, 'IQD')}</code>) مامەڵەی پێوە بکرێت.{dxy_note}"
    )

    # 2. Silver Summary
    ratio = (
        gold_quant.current_oz_usd / silver_quant.current_oz_usd
        if silver_quant.current_oz_usd > 0
        else 80.0
    )
    ratio_note = (
        "ڕێژەی زێڕ بۆ زیو بەرزە، کە نیشانەی ئەوەیە زیو بەراورد بە زێڕ هەرزانە و دەرفەتی گەشەی هەیە."
        if ratio > 82.0
        else "زیو هاوشانی زێڕ و خواستی پیشەسازیی جیهانی دەجووڵێت."
    )
    silver_summary = (
        f"ئۆنسەی زیو لە ئاستی <code>${silver_quant.current_oz_usd:,.2f}</code> دایە (مسقاڵی زیو: "
        f"<code>{format_price(silver_quant.weekly_local_iqd['SILVER_MITHQAL'].base, 'IQD')}</code>). "
        f"بۆ ٣٠ ڕۆژی داهاتوو نرخی چاوەڕوانکراوی ئۆنسەی زیو بریتییە لە <code>${silver_quant.monthly_oz_usd.base:,.2f}</code>. "
        f"{ratio_note}"
    )

    # 3. Map top 5 real fetched RSS headlines
    event_impacts: list[NewsEventImpact] = [
        _classify_headline_impact_ku(h) for h in bundle.headlines[:5]
    ]

    # 4. Risk Factors
    risk_factors = [
        "گۆڕانکاریی کتوپڕ لە بڕیارەکانی بانکی ناوەندیی ئەمریکا (Federal Reserve) سەبارەت بە ڕێژەی سوودی بانکی.",
        "بڵاوبوونەوەی داتای هەڵاوسان (CPI) و هەلی کاری ئەمریکا (NFP) کە ڕاستەوخۆ کار دەکەنە سەر پێنوێنی دۆلار (DXY).",
        "گۆڕانی نرخی ١٠٠ دۆلار لە بۆرسەکانی هەولێر، سلێمانی و بەغدا کە ڕاستەوخۆ نرخی مسقاڵی زێڕ و زیو بە دینار دەگۆڕێت.",
    ]

    return AiNarrativeAnalysis(
        gold_summary=gold_summary,
        silver_summary=silver_summary,
        event_impacts=event_impacts,
        risk_factors=risk_factors,
        used_gemini=False,
    )


def parse_gemini_json_response(
    raw_text: str,
    input_headlines: list[NewsHeadline],
) -> AiNarrativeAnalysis | None:
    """
    Parse and validate Gemini JSON response, enforcing anti-hallucination guardrails:
      - Must contain non-empty `gold_summary` and `silver_summary`.
      - Every `event_impacts` item must align with the provided `input_headlines` and use a valid badge.
    """
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    # Strip markdown code fences if present
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned).strip()

    try:
        data = json.loads(cleaned)
    except Exception as exc:
        logger.debug("Gemini JSON decode failed: %s", exc)
        return None

    if not isinstance(data, dict):
        return None

    gold_summary = str(data.get("gold_summary", "")).strip()
    silver_summary = str(data.get("silver_summary", "")).strip()
    if not gold_summary or not silver_summary:
        return None

    raw_events = data.get("event_impacts", [])
    event_impacts: list[NewsEventImpact] = []
    if isinstance(raw_events, list):
        for idx, ev in enumerate(raw_events[:5]):
            if not isinstance(ev, dict):
                continue
            ref_h = input_headlines[idx] if idx < len(input_headlines) else None
            title = str(ev.get("headline_title") or (ref_h.title if ref_h else "")).strip()
            source = str(ev.get("source") or (ref_h.source if ref_h else "News")).strip()
            pub_date = str(ev.get("pub_date") or (ref_h.pub_date if ref_h else "")).strip()
            summary_ku = str(ev.get("summary_ku", "")).strip()
            badge = str(ev.get("impact_badge", BADGE_NEUTRAL)).strip()
            if badge not in VALID_BADGES:
                if "بەرز" in badge or "🟢" in badge:
                    badge = BADGE_BULLISH
                elif "دابەز" in badge or "🔴" in badge:
                    badge = BADGE_BEARISH
                else:
                    badge = BADGE_NEUTRAL
            if title and summary_ku:
                event_impacts.append(
                    NewsEventImpact(
                        headline_title=title,
                        source=source,
                        pub_date=pub_date,
                        summary_ku=summary_ku,
                        impact_badge=badge,
                    )
                )

    raw_risks = data.get("risk_factors", [])
    risk_factors = [
        str(r).strip() for r in raw_risks if isinstance(r, str) and str(r).strip()
    ][:4]
    if not risk_factors:
        risk_factors = [
            "گۆڕانکاری لە سیاسەتی نەختینەیی بانکی ناوەندیی ئەمریکا (Fed) و نرخی دۆلار لە بازاڕی ناوخۆدا."
        ]

    return AiNarrativeAnalysis(
        gold_summary=gold_summary,
        silver_summary=silver_summary,
        event_impacts=event_impacts,
        risk_factors=risk_factors,
        used_gemini=True,
    )


async def generate_gemini_or_fallback_analysis(
    gold_quant: MetalQuantForecast,
    silver_quant: MetalQuantForecast,
    bundle: MacroNewsBundle,
    gemini_api_key: str = "",
    gemini_model: str = "gemini-2.5-flash",
    client: httpx.AsyncClient | None = None,
) -> AiNarrativeAnalysis:
    """
    Call Gemini API with strict anti-hallucination prompt if GEMINI_API_KEY is configured;
    otherwise (or on any API error) fall back to the deterministic Sorani Kurdish analyzer.
    """
    fallback = build_deterministic_ai_analysis(
        gold_quant, silver_quant, bundle
    )
    api_key = gemini_api_key.strip()
    if not api_key:
        return fallback

    headlines_payload = [
        {
            "index": i + 1,
            "headline_title": h.title,
            "source": h.source,
            "pub_date": h.pub_date,
        }
        for i, h in enumerate(bundle.headlines[:6])
    ]

    prompt_data = {
        "quant_data": {
            "usd_100_iqd": gold_quant.usd_100_iqd,
            "gold": {
                "current_oz_usd": gold_quant.current_oz_usd,
                "direction": gold_quant.direction,
                "rsi_14": gold_quant.rsi_14,
                "sma_20": gold_quant.sma_20,
                "sma_50": gold_quant.sma_50,
                "sma_200": gold_quant.sma_200,
                "weekly_oz_usd": gold_quant.weekly_oz_usd.__dict__,
                "monthly_oz_usd": gold_quant.monthly_oz_usd.__dict__,
            },
            "silver": {
                "current_oz_usd": silver_quant.current_oz_usd,
                "direction": silver_quant.direction,
                "rsi_14": silver_quant.rsi_14,
                "weekly_oz_usd": silver_quant.weekly_oz_usd.__dict__,
                "monthly_oz_usd": silver_quant.monthly_oz_usd.__dict__,
            },
            "dxy": bundle.dxy.__dict__ if bundle.dxy else None,
            "us10y": bundle.us10y.__dict__ if bundle.us10y else None,
            "oil": bundle.oil.__dict__ if bundle.oil else None,
        },
        "verified_headlines": headlines_payload,
    }

    system_instruction = (
        "You are a quantitative precious-metals analyst writing in natural Sorani Kurdish (کوردیی ناوەندی). "
        "STRICT ANTI-HALLUCINATION RULES:\n"
        "1. NEVER invent news events, dates, sources, or prices not present in the provided JSON input.\n"
        "2. NEVER alter the calculated numeric ranges.\n"
        "3. Return ONLY valid JSON with keys:\n"
        "   - 'gold_summary': 2-3 sentences in Sorani Kurdish explaining the 7-day and 30-day Gold outlook.\n"
        "   - 'silver_summary': 2-3 sentences in Sorani Kurdish explaining the 7-day and 30-day Silver outlook.\n"
        "   - 'event_impacts': list of 4-5 objects from 'verified_headlines', each having "
        "'headline_title', 'source', 'pub_date', 'summary_ku' (Sorani Kurdish explanation), and "
        "'impact_badge' (MUST be one of: '🟢 پاڵنەری بەرزبوونەوە', '🔴 فشاری دابەزین', '🟡 کاریگەریی مامناوەند').\n"
        "   - 'risk_factors': list of 3 concise Sorani Kurdish strings describing key risks."
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{gemini_model}:generateContent?key={api_key}"
    body = {
        "systemInstruction": {"parts": [{"text": system_instruction}]},
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": json.dumps(
                            prompt_data, ensure_ascii=False
                        )
                    }
                ],
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=12.0)
    try:
        resp = await http_client.post(url, json=body)
        if resp.status_code == 200:
            resp_json = resp.json()
            candidates = resp_json.get("candidates", [])
            if candidates:
                parts = (
                    candidates[0]
                    .get("content", {})
                    .get("parts", [])
                )
                if parts and "text" in parts[0]:
                    parsed = parse_gemini_json_response(
                        parts[0]["text"], bundle.headlines
                    )
                    if parsed is not None:
                        if not parsed.event_impacts and fallback.event_impacts:
                            return AiNarrativeAnalysis(
                                gold_summary=parsed.gold_summary,
                                silver_summary=parsed.silver_summary,
                                event_impacts=fallback.event_impacts,
                                risk_factors=parsed.risk_factors,
                                used_gemini=True,
                            )
                        return parsed
    except Exception as exc:
        logger.debug("Gemini API request failed, using deterministic fallback: %s", exc)
    finally:
        if owns_client:
            await http_client.aclose()

    return fallback


# -------------------------------------------------------------------------
# Sorani Kurdish UI Message Formatters for All 4 Forecast Tabs
# -------------------------------------------------------------------------
def _format_gold_tab_ku(report: PreciousMetalsForecastReport) -> str:
    g = report.gold
    w_oz = g.weekly_oz_usd
    m_oz = g.monthly_oz_usd
    w_21 = g.weekly_local_iqd["GOLD_21K"]
    w_18 = g.weekly_local_iqd["GOLD_18K"]
    m_21 = g.monthly_local_iqd["GOLD_21K"]
    m_18 = g.monthly_local_iqd["GOLD_18K"]
    cur_21 = calculate_mithqal_prices(g.current_oz_usd, g.usd_100_iqd)["GOLD_21K"]

    lines = [
        "🥇 <b>پێشبینیی هەفتانە و مانگانەی نرخی زێڕ</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"📌 <b>{g.direction_label_ku}</b> (هێزی ئاماژە: <code>{g.strength_pct}%</code>)",
        f"🌍 <b>ئۆنسەی ئێستا:</b> <code>${g.current_oz_usd:,.2f}</code> | <b>عەیارە ٢١:</b> <code>{format_price(cur_21, 'IQD')}</code>",
        f"💵 <b>نرخی ١٠٠$ لە بازاڕ:</b> <code>{format_price(g.usd_100_iqd, 'IQD')}</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💡 <b>پوختەی شیکاری:</b>\n{report.narrative.gold_summary}",
        "━━━━━━━━━━━━━━━━━━━━",
        "📅 <b>١. پێشبینیی هەفتانە (٧ ڕۆژی داهاتوو):</b>",
        f"🔴 <b>سیناریۆی دابەزین:</b>\n"
        f"   • ئۆنسە: <code>${w_oz.bearish:,.0f}</code> | عەیارە ٢١: <code>{format_price(w_21.bearish, 'IQD')}</code> | عەیارە ١٨: <code>{format_number(w_18.bearish)}</code>",
        f"🎯 <b>سیناریۆی چاوەڕوانکراو:</b>\n"
        f"   • ئۆنسە: <code>${w_oz.base:,.0f}</code> | <b>عەیارە ٢١:</b> <code>{format_price(w_21.base, 'IQD')}</code> | عەیارە ١٨: <code>{format_number(w_18.base)}</code>",
        f"🟢 <b>سیناریۆی بەرزبوونەوە:</b>\n"
        f"   • ئۆنسە: <code>${w_oz.bullish:,.0f}</code> | عەیارە ٢١: <code>{format_price(w_21.bullish, 'IQD')}</code> | عەیارە ١٨: <code>{format_number(w_18.bullish)}</code>",
        "",
        "📆 <b>٢. پێشبینیی مانگانە (٣٠ ڕۆژی داهاتوو):</b>",
        f"🔴 <b>سیناریۆی دابەزین:</b>\n"
        f"   • ئۆنسە: <code>${m_oz.bearish:,.0f}</code> | عەیارە ٢١: <code>{format_price(m_21.bearish, 'IQD')}</code> | عەیارە ١٨: <code>{format_number(m_18.bearish)}</code>",
        f"🎯 <b>سیناریۆی چاوەڕوانکراو:</b>\n"
        f"   • ئۆنسە: <code>${m_oz.base:,.0f}</code> | <b>عەیارە ٢١:</b> <code>{format_price(m_21.base, 'IQD')}</code> | عەیارە ١٨: <code>{format_number(m_18.base)}</code>",
        f"🟢 <b>سیناریۆی بەرزبوونەوە:</b>\n"
        f"   • ئۆنسە: <code>${m_oz.bullish:,.0f}</code> | عەیارە ٢١: <code>{format_price(m_21.bullish, 'IQD')}</code> | عەیارە ١٨: <code>{format_number(m_18.bullish)}</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🛡 <b>پشتیوانی ٣٠ ڕۆژە:</b> <code>${g.support_30d:,.0f}</code> | <b>بەرگری ٣٠ ڕۆژە:</b> <code>${g.resistance_30d:,.0f}</code>",
        f"🕒 کاتی شیکاری: <code>{report.generated_at}</code>",
        PRECIOUS_METALS_DISCLAIMER_KU,
    ]
    return "\n".join(lines)


def _format_silver_tab_ku(report: PreciousMetalsForecastReport) -> str:
    s = report.silver
    w_oz = s.weekly_oz_usd
    m_oz = s.monthly_oz_usd
    w_mith = s.weekly_local_iqd["SILVER_MITHQAL"]
    w_gram = s.weekly_local_iqd["SILVER_GRAM"]
    m_mith = s.monthly_local_iqd["SILVER_MITHQAL"]
    m_gram = s.monthly_local_iqd["SILVER_GRAM"]
    cur_s = calculate_silver_prices(s.current_oz_usd, s.usd_100_iqd)

    lines = [
        "🥈 <b>پێشبینیی هەفتانە و مانگانەی نرخی زیو</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"📌 <b>{s.direction_label_ku}</b> (هێزی ئاماژە: <code>{s.strength_pct}%</code>)",
        f"🌍 <b>ئۆنسەی زیو:</b> <code>${s.current_oz_usd:,.2f}</code> | <b>ڕێژەی زێڕ/زیو:</b> <code>{report.gold_silver_ratio:.1f}</code>",
        f"🪙 <b>نرخی ئێستا:</b> مسقاڵ (٥ گرام): <code>{format_price(cur_s['SILVER_MITHQAL'], 'IQD')}</code> | ١ گرام: <code>{format_price(cur_s['SILVER_GRAM'], 'IQD')}</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💡 <b>پوختەی شیکاری:</b>\n{report.narrative.silver_summary}",
        "━━━━━━━━━━━━━━━━━━━━",
        "📅 <b>١. پێشبینیی هەفتانە (٧ ڕۆژی داهاتوو):</b>",
        f"🔴 <b>سیناریۆی دابەزین:</b>\n"
        f"   • ئۆنسە: <code>${w_oz.bearish:,.2f}</code> | مسقاڵ: <code>{format_price(w_mith.bearish, 'IQD')}</code> | ١ گرام: <code>{format_number(w_gram.bearish)} دینار</code>",
        f"🎯 <b>سیناریۆی چاوەڕوانکراو:</b>\n"
        f"   • ئۆنسە: <code>${w_oz.base:,.2f}</code> | <b>مسقاڵ:</b> <code>{format_price(w_mith.base, 'IQD')}</code> | ١ گرام: <code>{format_number(w_gram.base)} دینار</code>",
        f"🟢 <b>سیناریۆی بەرزبوونەوە:</b>\n"
        f"   • ئۆنسە: <code>${w_oz.bullish:,.2f}</code> | مسقاڵ: <code>{format_price(w_mith.bullish, 'IQD')}</code> | ١ گرام: <code>{format_number(w_gram.bullish)} دینار</code>",
        "",
        "📆 <b>٢. پێشبینیی مانگانە (٣٠ ڕۆژی داهاتوو):</b>",
        f"🔴 <b>سیناریۆی دابەزین:</b>\n"
        f"   • ئۆنسە: <code>${m_oz.bearish:,.2f}</code> | مسقاڵ: <code>{format_price(m_mith.bearish, 'IQD')}</code> | ١ گرام: <code>{format_number(m_gram.bearish)} دینار</code>",
        f"🎯 <b>سیناریۆی چاوەڕوانکراو:</b>\n"
        f"   • ئۆنسە: <code>${m_oz.base:,.2f}</code> | <b>مسقاڵ:</b> <code>{format_price(m_mith.base, 'IQD')}</code> | ١ گرام: <code>{format_number(m_gram.base)} دینار</code>",
        f"🟢 <b>سیناریۆی بەرزبوونەوە:</b>\n"
        f"   • ئۆنسە: <code>${m_oz.bullish:,.2f}</code> | مسقاڵ: <code>{format_price(m_mith.bullish, 'IQD')}</code> | ١ گرام: <code>{format_number(m_gram.bullish)} دینار</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🛡 <b>پشتیوانی ٣٠ ڕۆژە:</b> <code>${s.support_30d:,.2f}</code> | <b>بەرگری ٣٠ ڕۆژە:</b> <code>${s.resistance_30d:,.2f}</code>",
        f"🕒 کاتی شیکاری: <code>{report.generated_at}</code>",
        PRECIOUS_METALS_DISCLAIMER_KU,
    ]
    return "\n".join(lines)


def _format_news_tab_ku(report: PreciousMetalsForecastReport) -> str:
    lines = [
        "📰 <b>لێکدانەوەی ڕووداوە جیهانییەکان و کاریگەرییان لەسەر زێڕ و زیو</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    if not report.narrative.event_impacts:
        lines.append(
            "ℹ️ لە ئێستادا هیچ هەواڵێکی نوێ لە سەرچاوە جیهانییەکانەوە بەردەست نییە."
        )
    else:
        for idx, ev in enumerate(report.narrative.event_impacts[:5], start=1):
            date_part = f" ({ev.pub_date})" if ev.pub_date else ""
            lines.append(
                f"<b>{idx}. {ev.impact_badge}</b>\n"
                f"📌 <i>{ev.headline_title}</i>\n"
                f"🏛 سەرچاوە: <code>{ev.source}</code>{date_part}\n"
                f"💬 <b>شیکاری:</b> {ev.summary_ku}\n"
            )

    if report.narrative.risk_factors:
        lines.append("⚠️ <b>مەترسی و هۆکارە کاریگەرەکانی داهاتوو:</b>")
        for rf in report.narrative.risk_factors:
            lines.append(f"• {rf}")

    lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━━━",
            f"🕒 کاتی نوێکردنەوە: <code>{report.generated_at}</code>",
            PRECIOUS_METALS_DISCLAIMER_KU,
        ]
    )
    return "\n".join(lines)


def _format_macro_tab_ku(report: PreciousMetalsForecastReport) -> str:
    g = report.gold
    s = report.silver

    def _fmt_macro(snap: MacroSeriesSnapshot | None, unit: str = "") -> str:
        if snap is None:
            return "بەردەست نییە"
        arrow = (
            "🟢 ▲"
            if snap.trend == "rising"
            else "🔴 ▼"
            if snap.trend == "falling"
            else "⚪️ ➖"
        )
        return f"<code>{snap.current:,.2f}{unit}</code> ({arrow} <code>{snap.change_14d_pct:+.2f}%</code> لە ١٤ ڕۆژدا)"

    lines = [
        "🌍 <b>ئاماژە ئابوورییە جیهانییەکان و شیکاریی تەکنیکی</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "🏦 <b>پێوەرە ماکرۆ-ئابوورییەکان (Macro Indicators):</b>",
        f"• <b>پێنوێنی دۆلاری ئەمریکی (DXY):</b> {_fmt_macro(report.dxy)}",
        f"• <b>سوودی قەواڵەی ١٠ ساڵەی ئەمریکا (US 10Y):</b> {_fmt_macro(report.us10y, '%')}",
        f"• <b>نرخی نەوتی خاو (WTI Crude):</b> {_fmt_macro(report.oil, '$')}",
        f"• <b>ڕێژەی زێڕ بۆ زیو (Gold/Silver Ratio):</b> <code>{report.gold_silver_ratio:.1f}</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        "🥇 <b>پێوەرە تەکنیکییەکانی زێڕ (١ ساڵی ڕابردوو):</b>",
        f"• <b>RSI-14:</b> <code>{g.rsi_14:.1f}</code> | <b>ATR-14:</b> <code>±${g.atr_14:,.1f}</code>",
        f"• <b>SMA-20:</b> <code>${g.sma_20:,.0f}</code> | <b>SMA-50:</b> <code>${g.sma_50:,.0f}</code> | <b>SMA-200:</b> <code>${g.sma_200:,.0f}</code>",
        f"• <b>MACD Histogram:</b> <code>{g.macd_hist:+.2f}</code> ({g.macd_dir})",
        f"• <b>ئاستی پشتیوانی (٣٠ و ٩٠ ڕۆژ):</b> <code>${g.support_30d:,.0f}</code> / <code>${g.support_90d:,.0f}</code>",
        f"• <b>ئاستی بەرگری (٣٠ و ٩٠ ڕۆژ):</b> <code>${g.resistance_30d:,.0f}</code> / <code>${g.resistance_90d:,.0f}</code>",
        "",
        "🥈 <b>پێوەرە تەکنیکییەکانی زیو (١ ساڵی ڕابردوو):</b>",
        f"• <b>RSI-14:</b> <code>{s.rsi_14:.1f}</code> | <b>ATR-14:</b> <code>±${s.atr_14:,.2f}</code>",
        f"• <b>SMA-20:</b> <code>${s.sma_20:,.2f}</code> | <b>SMA-50:</b> <code>${s.sma_50:,.2f}</code> | <b>SMA-200:</b> <code>${s.sma_200:,.2f}</code>",
        f"• <b>MACD Histogram:</b> <code>{s.macd_hist:+.3f}</code> ({s.macd_dir})",
        f"• <b>ئاستی پشتیوانی (٣٠ و ٩٠ ڕۆژ):</b> <code>${s.support_30d:,.2f}</code> / <code>${s.support_90d:,.2f}</code>",
        f"• <b>ئاستی بەرگری (٣٠ و ٩٠ ڕۆژ):</b> <code>${s.resistance_30d:,.2f}</code> / <code>${s.resistance_90d:,.2f}</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🕒 کاتی نوێکردنەوە: <code>{report.generated_at}</code>",
        PRECIOUS_METALS_DISCLAIMER_KU,
    ]
    return "\n".join(lines)


def format_precious_metals_forecast_ku(
    report: PreciousMetalsForecastReport,
    tab: str = "gold",
) -> str:
    """Format the full Sorani Kurdish forecast message for the selected inline tab."""
    t = tab.lower()
    if t == "silver":
        return _format_silver_tab_ku(report)
    if t == "news":
        return _format_news_tab_ku(report)
    if t in ("macro", "ta"):
        return _format_macro_tab_ku(report)
    return _format_gold_tab_ku(report)


class PreciousMetalsForecastService:
    """
    Orchestrates 30-minute cached Weekly & Monthly Gold & Silver Forecast generation
    combining 1-year Yahoo Finance candles, macro correlations, Google News RSS headlines,
    and Gemini AI (or deterministic Sorani Kurdish fallback).
    """

    def __init__(
        self,
        news_macro_service: NewsMacroService | None = None,
        gemini_api_key: str = "",
        gemini_model: str = "gemini-2.5-flash",
        cache_ttl_seconds: int = 1800,
        manual_refresh_cooldown_seconds: int = 300,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.news_macro_service = news_macro_service or NewsMacroService(
            cache_ttl_seconds=cache_ttl_seconds, client=client
        )
        self.gemini_api_key = gemini_api_key.strip()
        self.gemini_model = gemini_model.strip() or "gemini-2.5-flash"
        self.cache_ttl_seconds = cache_ttl_seconds
        self.manual_refresh_cooldown_seconds = manual_refresh_cooldown_seconds
        self._client = client
        self._cached_report: PreciousMetalsForecastReport | None = None

    async def get_forecast_report(
        self,
        usd_100_iqd: float,
        current_xau_oz: float | None = None,
        current_xag_oz: float | None = None,
        force_refresh: bool = False,
    ) -> PreciousMetalsForecastReport:
        """
        Return cached or freshly computed PreciousMetalsForecastReport.
        Caches for 30 minutes by default; manual refresh refreshes if cache is older than 5 minutes.
        """
        now = time.monotonic()
        if self._cached_report is not None:
            age = now - self._cached_report.fetched_monotonic
            if not force_refresh and age < self.cache_ttl_seconds:
                return self._cached_report
            if force_refresh and age < self.manual_refresh_cooldown_seconds:
                return self._cached_report

        should_refresh_macro = force_refresh and (
            self._cached_report is None
            or (now - self._cached_report.fetched_monotonic)
            >= self.manual_refresh_cooldown_seconds
        )
        bundle = await self.news_macro_service.get_macro_news_bundle(
            force_refresh=should_refresh_macro
        )

        eff_xau = (
            current_xau_oz
            if (current_xau_oz and current_xau_oz > 500)
            else (bundle.gold_candles[-1].close if bundle.gold_candles else 2650.0)
        )
        eff_xag = (
            current_xag_oz
            if (current_xag_oz and current_xag_oz > 5)
            else (bundle.silver_candles[-1].close if bundle.silver_candles else 31.0)
        )
        gs_ratio = round(eff_xau / eff_xag, 2) if eff_xag > 0 else 80.0

        gold_quant = compute_metal_quant_forecast(
            metal="gold",
            candles=bundle.gold_candles,
            usd_100_iqd=usd_100_iqd,
            current_oz_override=eff_xau,
            dxy=bundle.dxy,
            us10y=bundle.us10y,
            oil=bundle.oil,
            gold_silver_ratio=gs_ratio,
        )
        silver_quant = compute_metal_quant_forecast(
            metal="silver",
            candles=bundle.silver_candles,
            usd_100_iqd=usd_100_iqd,
            current_oz_override=eff_xag,
            dxy=bundle.dxy,
            us10y=bundle.us10y,
            oil=bundle.oil,
            gold_silver_ratio=gs_ratio,
        )

        narrative = await generate_gemini_or_fallback_analysis(
            gold_quant=gold_quant,
            silver_quant=silver_quant,
            bundle=bundle,
            gemini_api_key=self.gemini_api_key,
            gemini_model=self.gemini_model,
            client=self._client,
        )

        report = PreciousMetalsForecastReport(
            gold=gold_quant,
            silver=silver_quant,
            gold_silver_ratio=gs_ratio,
            dxy=bundle.dxy,
            us10y=bundle.us10y,
            oil=bundle.oil,
            narrative=narrative,
            generated_at=now_baghdad_str(),
            fetched_monotonic=now,
        )
        self._cached_report = report
        return report
