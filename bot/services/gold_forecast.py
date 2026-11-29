"""
Gold Price Prediction & Technical Analysis Engine (🔮 پێشبینیی نرخی زێڕ).

Fetches daily historical OHLCV candles for Gold (GC=F) from Yahoo Finance's public chart API,
caches results for 15 minutes, computes pure-Python technical indicators:
  - Trend: SMA-7, SMA-20, EMA-50, 14-day Linear Regression Slope
  - Momentum: RSI-14, MACD (12, 26, 9) histogram direction
  - Volatility & Levels: ATR-14, 7-day & 30-day Support & Resistance
and generates 24-hour and 7-day projected ranges for both Global Ounce (USD)
and Local Kurdistan Mithqal (18K, 21K, 22K, 24K in IQD).
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import math
import time
import httpx

from bot.services.calculator import calculate_mithqal_prices
from bot.utils.text import format_number, format_price, now_baghdad_str

logger = logging.getLogger(__name__)

YAHOO_GOLD_CHART_URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/GC=F?range=3mo&interval=1d"
)

FORECAST_DISCLAIMER_KU = (
    "⚠️ تێبینی: ئەمە شیکاریی تەکنیکی و ئامارییە لەسەر بنەمای داتای بۆرسەی جیهانی "
    "و ڕاوێژی دارایی یان گرەنتیی ١٠٠٪ نییە."
)


@dataclass(frozen=True)
class OhlcvCandle:
    """Single daily OHLCV candle for gold."""

    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(frozen=True)
class PriceBand:
    """Projected low / expected / high price band."""

    low: float
    expected: float
    high: float


@dataclass(frozen=True)
class GoldForecastReport:
    """Complete technical analysis and 24h / 7d price forecast for gold."""

    current_oz_usd: float
    usd_100_iqd: float
    direction: str  # 'BULLISH' | 'BEARISH' | 'NEUTRAL'
    direction_label_ku: str
    strength_pct: int  # 0 .. 100
    sma_7: float
    sma_20: float
    ema_50: float
    slope_14d: float
    rsi_14: float
    macd_line: float
    macd_signal: float
    macd_hist: float
    macd_hist_direction: str  # 'rising' | 'falling' | 'flat'
    atr_14: float
    support_7d: float
    resistance_7d: float
    support_30d: float
    resistance_30d: float
    oz_24h: PriceBand
    oz_7d: PriceBand
    mithqal_24h: dict[str, PriceBand]  # keys: GOLD_18K, GOLD_21K, GOLD_22K, GOLD_24K
    mithqal_7d: dict[str, PriceBand]
    reasons_ku: list[str]
    generated_at: str


# -------------------------------------------------------------------------
# Pure-Python Technical Indicator Functions
# -------------------------------------------------------------------------
def compute_sma(values: list[float], period: int) -> float:
    """Compute Simple Moving Average over the last `period` values."""
    if not values:
        return 0.0
    window = values[-period:] if len(values) >= period else values
    return sum(window) / len(window)


def compute_ema_series(values: list[float], period: int) -> list[float]:
    """Compute Exponential Moving Average series for a list of prices."""
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    ema_vals: list[float] = [values[0]]
    for price in values[1:]:
        ema_vals.append(price * k + ema_vals[-1] * (1.0 - k))
    return ema_vals


def compute_ema(values: list[float], period: int) -> float:
    """Return the latest EMA value for the given period."""
    series = compute_ema_series(values, period)
    return series[-1] if series else 0.0


def compute_linear_regression_slope(values: list[float], period: int = 14) -> float:
    """Compute least-squares linear regression slope (USD change per day) over the last `period` points."""
    window = values[-period:] if len(values) >= period else values
    n = len(window)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(window) / n
    num = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(window))
    den = sum((i - x_mean) ** 2 for i in range(n))
    return num / den if den > 0 else 0.0


def compute_rsi(closes: list[float], period: int = 14) -> float:
    """Compute Wilder's Relative Strength Index (RSI-14) in range [0, 100]."""
    if len(closes) < 2:
        return 50.0

    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(0.0, d) for d in deltas]
    losses = [max(0.0, -d) for d in deltas]

    if len(deltas) <= period:
        avg_gain = sum(gains) / len(gains)
        avg_loss = sum(losses) / len(losses)
    else:
        avg_gain = sum(gains[:period]) / period
        avg_loss = sum(losses[:period]) / period
        for g, l in zip(gains[period:], losses[period:]):
            avg_gain = (avg_gain * (period - 1) + g) / period
            avg_loss = (avg_loss * (period - 1) + l) / period

    if avg_loss < 1e-9 and avg_gain < 1e-9:
        return 50.0
    if avg_loss < 1e-9:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def compute_macd(
    closes: list[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[float, float, float, str]:
    """
    Compute MACD (12, 26, 9) and return:
    (macd_line, signal_line, histogram, histogram_direction['rising'|'falling'|'flat']).
    """
    if len(closes) < 2:
        return 0.0, 0.0, 0.0, "flat"

    ema_fast = compute_ema_series(closes, fast)
    ema_slow = compute_ema_series(closes, slow)
    macd_series = [f - s for f, s in zip(ema_fast, ema_slow)]
    signal_series = compute_ema_series(macd_series, signal)
    hist_series = [m - s for m, s in zip(macd_series, signal_series)]

    curr_hist = hist_series[-1]
    prev_hist = hist_series[-2] if len(hist_series) >= 2 else curr_hist
    diff = curr_hist - prev_hist
    if diff > 0.05:
        direction = "rising"
    elif diff < -0.05:
        direction = "falling"
    else:
        direction = "flat"

    return macd_series[-1], signal_series[-1], curr_hist, direction


def compute_atr(candles: list[OhlcvCandle], period: int = 14) -> float:
    """Compute Average True Range (ATR-14) in USD."""
    if not candles:
        return 25.0
    if len(candles) == 1:
        return max(5.0, candles[0].high - candles[0].low)

    true_ranges: list[float] = []
    for i in range(1, len(candles)):
        c = candles[i]
        prev_close = candles[i - 1].close
        tr = max(
            c.high - c.low,
            abs(c.high - prev_close),
            abs(c.low - prev_close),
        )
        true_ranges.append(tr)

    window = true_ranges[-period:] if len(true_ranges) >= period else true_ranges
    atr = sum(window) / len(window)
    return max(5.0, atr)


def compute_support_resistance(
    candles: list[OhlcvCandle],
) -> tuple[float, float, float, float]:
    """Return (support_7d, resistance_7d, support_30d, resistance_30d)."""
    if not candles:
        return 2600.0, 2700.0, 2550.0, 2750.0

    last_7 = candles[-7:]
    last_30 = candles[-30:]

    sup_7 = min(c.low for c in last_7)
    res_7 = max(c.high for c in last_7)
    sup_30 = min(c.low for c in last_30)
    res_30 = max(c.high for c in last_30)

    return sup_7, res_7, sup_30, res_30


def parse_yahoo_chart_json(payload: dict) -> list[OhlcvCandle]:
    """Extract clean daily OHLCV candles from Yahoo Finance v8 chart JSON payload."""
    try:
        result_list = payload.get("chart", {}).get("result", [])
        if not result_list:
            return []
        node = result_list[0]
        timestamps = node.get("timestamp", [])
        quote_list = node.get("indicators", {}).get("quote", [])
        if not timestamps or not quote_list:
            return []
        quote = quote_list[0]
        opens = quote.get("open", [])
        highs = quote.get("high", [])
        lows = quote.get("low", [])
        closes = quote.get("close", [])
        volumes = quote.get("volume", [])

        candles: list[OhlcvCandle] = []
        for idx, ts in enumerate(timestamps):
            c_val = closes[idx] if idx < len(closes) else None
            if c_val is None or float(c_val) <= 0:
                continue
            close_f = float(c_val)
            open_f = float(opens[idx]) if (idx < len(opens) and opens[idx] is not None) else close_f
            high_f = float(highs[idx]) if (idx < len(highs) and highs[idx] is not None) else max(open_f, close_f)
            low_f = float(lows[idx]) if (idx < len(lows) and lows[idx] is not None) else min(open_f, close_f)
            vol_f = float(volumes[idx]) if (idx < len(volumes) and volumes[idx] is not None) else 0.0
            candles.append(
                OhlcvCandle(
                    timestamp=int(ts),
                    open=open_f,
                    high=max(high_f, close_f),
                    low=min(low_f, close_f),
                    close=close_f,
                    volume=vol_f,
                )
            )
        return candles[-60:]
    except Exception as exc:
        logger.debug("Failed to parse Yahoo chart payload: %s", exc)
        return []


def _oz_band_to_mithqal_bands(
    oz_band: PriceBand, usd_100_iqd: float
) -> dict[str, PriceBand]:
    """Convert a global ounce PriceBand (low, expected, high) into local Mithqal IQD bands for 18K/21K/22K/24K."""
    low_m = calculate_mithqal_prices(oz_band.low, usd_100_iqd, round_step=500)
    exp_m = calculate_mithqal_prices(oz_band.expected, usd_100_iqd, round_step=500)
    high_m = calculate_mithqal_prices(oz_band.high, usd_100_iqd, round_step=500)

    bands: dict[str, PriceBand] = {}
    for code in ("GOLD_24K", "GOLD_22K", "GOLD_21K", "GOLD_18K"):
        bands[code] = PriceBand(
            low=low_m[code],
            expected=exp_m[code],
            high=high_m[code],
        )
    return bands


def build_forecast_from_candles(
    candles: list[OhlcvCandle],
    usd_100_iqd: float,
    current_oz_override: float | None = None,
) -> GoldForecastReport:
    """
    Run technical analysis on 60 days of daily gold candles and produce a
    structured 24-hour and 7-day forecast in USD and local Kurdistan Mithqal (IQD).
    """
    if not candles:
        base_oz = current_oz_override or 2650.0
        candles = [
            OhlcvCandle(
                timestamp=int(time.time()) - (60 - i) * 86400,
                open=base_oz - 10 + (i * 0.2),
                high=base_oz + 12 + (i * 0.2),
                low=base_oz - 15 + (i * 0.2),
                close=base_oz - 6 + (i * 0.1),
            )
            for i in range(60)
        ]

    # Rescale historical candles smoothly if live spot XAU_OZ differs from futures contract price
    last_candle_close = candles[-1].close
    current_oz = float(current_oz_override) if (current_oz_override and current_oz_override > 500) else last_candle_close

    if abs(current_oz - last_candle_close) > 1.0 and last_candle_close > 0:
        ratio = current_oz / last_candle_close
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

    sma_7 = compute_sma(closes, 7)
    sma_20 = compute_sma(closes, 20)
    ema_50 = compute_ema(closes, 50)
    slope_14d = compute_linear_regression_slope(closes, 14)
    rsi_14 = compute_rsi(closes, 14)
    macd_line, macd_sig, macd_hist, macd_dir = compute_macd(closes)
    atr_14 = compute_atr(candles, 14)
    sup_7, res_7, sup_30, res_30 = compute_support_resistance(candles)

    # Composite Technical Scoring (-100 .. +100)
    score = 0.0
    reasons_ku: list[str] = []

    # 1. Moving Average Alignment (SMA-7 vs SMA-20 & EMA-50)
    if current_oz > sma_7 > sma_20:
        score += 30.0
        reasons_ku.append(
            f"📈 نرخی ئێستا لە سەرووی تێکڕای جووڵاوەی ٧ ڕۆژە (<code>${sma_7:,.0f}</code>) و ٢٠ ڕۆژە (<code>${sma_20:,.0f}</code>)ـەوەیە، کە نیشانەی هێزی کڕیارانە."
        )
    elif current_oz < sma_7 < sma_20:
        score -= 30.0
        reasons_ku.append(
            f"📉 نرخی ئێستا لە خوار تێکڕای جووڵاوەی ٧ ڕۆژە (<code>${sma_7:,.0f}</code>) و ٢٠ ڕۆژە (<code>${sma_20:,.0f}</code>)ـەوەیە، کە نیشانەی فشاری فرۆشتنە."
        )
    else:
        reasons_ku.append(
            f"⚖️ نرخ لە نزیک تێکڕای جووڵاوەی ٢٠ ڕۆژە (<code>${sma_20:,.0f}</code>) جێگیر بووە."
        )

    if current_oz >= ema_50:
        score += 15.0
    else:
        score -= 15.0

    # 2. Linear Regression 14-day Trend Slope
    if slope_14d > 1.5:
        score += 20.0
        reasons_ku.append(
            f"📐 ئاراستەی ١٤ ڕۆژی ڕابردوو ڕوو لە بەرزبوونەوەیە بە تێکڕای <code>+${slope_14d:,.1f}</code> لە ڕۆژێکدا."
        )
    elif slope_14d < -1.5:
        score -= 20.0
        reasons_ku.append(
            f"📐 ئاراستەی ١٤ ڕۆژی ڕابردوو ڕوو لە دابەزینە بە تێکڕای <code>-${abs(slope_14d):,.1f}</code> لە ڕۆژێکدا."
        )

    # 3. RSI-14 Momentum & Overbought/Oversold Mean-Reversion
    if rsi_14 > 70.0:
        score -= 15.0  # Overbought pullback risk
        reasons_ku.append(
            f"⚠️ پێوەری <b>RSI-14</b> گەیشتووەتە <code>{rsi_14:.1f}</code> (تێربوونی کڕین - Overbought)، کە ئەگەری پشوودان یان دابەزینی کاتی زیاد دەکات."
        )
    elif rsi_14 < 30.0:
        score += 20.0  # Oversold bounce potential
        reasons_ku.append(
            f"💡 پێوەری <b>RSI-14</b> دابەزیوە بۆ <code>{rsi_14:.1f}</code> (تێربوونی فرۆشتن - Oversold)، کە ئەگەری گەڕانەوە و بەرزبوونەوە بەهێز دەکات."
        )
    elif rsi_14 >= 55.0:
        score += 15.0
        reasons_ku.append(
            f"💪 پێوەری <b>RSI-14</b> لە ئاستی <code>{rsi_14:.1f}</code> دایە و پاڵپشتی بەردەوامبوونی بەرزبوونەوە دەکات."
        )
    elif rsi_14 <= 45.0:
        score -= 15.0
        reasons_ku.append(
            f"📉 پێوەری <b>RSI-14</b> لە ئاستی <code>{rsi_14:.1f}</code> دایە و لاوازیی تەوژمی کڕین پیشان دەدات."
        )
    else:
        reasons_ku.append(
            f"➖ پێوەری <b>RSI-14</b> لە ئاستێکی هاوسەنگدایە (<code>{rsi_14:.1f}</code>)."
        )

    # 4. MACD Histogram Momentum
    if macd_hist > 0 and macd_dir == "rising":
        score += 20.0
        reasons_ku.append("📊 پێوەری <b>MACD</b> تەوژمی ئەرێنی (Bullish Momentum) و ڕوو لە هەڵکشان پیشان دەدات.")
    elif macd_hist < 0 and macd_dir == "falling":
        score -= 20.0
        reasons_ku.append("📊 پێوەری <b>MACD</b> تەوژمی نەرێنی (Bearish Momentum) و ڕوو لە داکشان پیشان دەدات.")

    # 5. Support & Resistance Proximity
    reasons_ku.append(
        f"🛡 نزیکترین ئاستی پشتیوانی (Support): <code>${sup_7:,.0f}</code> | ئاستی بەرگری (Resistance): <code>${res_7:,.0f}</code>."
    )

    score = max(-100.0, min(100.0, score))

    if score >= 20.0:
        direction = "BULLISH"
        direction_label_ku = "🟢 ئاراستە: بەرزبوونەوە (Bullish)"
        strength_pct = min(95, int(round(50 + score * 0.45)))
    elif score <= -20.0:
        direction = "BEARISH"
        direction_label_ku = "🔴 ئاراستە: دابەزین (Bearish)"
        strength_pct = min(95, int(round(50 + abs(score) * 0.45)))
    else:
        direction = "NEUTRAL"
        direction_label_ku = "🟡 ئاراستە: جێگیر / چاوەڕوانی (Neutral)"
        strength_pct = int(round(50 + abs(score) * 0.3))

    # Calculate Projected 24h and 7d Ounce Price Bands using damped slope + ATR-14 volatility
    bias_factor = (score / 100.0) * (atr_14 * 0.35)
    daily_drift = (slope_14d * 0.35) + bias_factor

    exp_24h = round(current_oz + daily_drift, 2)
    low_24h = round(min(current_oz, exp_24h) - atr_14 * 0.85, 2)
    high_24h = round(max(current_oz, exp_24h) + atr_14 * 0.85, 2)
    oz_24h = PriceBand(low=low_24h, expected=exp_24h, high=high_24h)

    exp_7d = round(current_oz + daily_drift * 3.8, 2)
    atr_7d = atr_14 * math.sqrt(5.0)  # 5 trading days in a calendar week
    low_7d = round(min(current_oz, exp_7d) - atr_7d * 0.9, 2)
    high_7d = round(max(current_oz, exp_7d) + atr_7d * 0.9, 2)
    oz_7d = PriceBand(low=low_7d, expected=exp_7d, high=high_7d)

    mithqal_24h = _oz_band_to_mithqal_bands(oz_24h, usd_100_iqd)
    mithqal_7d = _oz_band_to_mithqal_bands(oz_7d, usd_100_iqd)

    return GoldForecastReport(
        current_oz_usd=round(current_oz, 2),
        usd_100_iqd=round(usd_100_iqd),
        direction=direction,
        direction_label_ku=direction_label_ku,
        strength_pct=strength_pct,
        sma_7=round(sma_7, 2),
        sma_20=round(sma_20, 2),
        ema_50=round(ema_50, 2),
        slope_14d=round(slope_14d, 2),
        rsi_14=round(rsi_14, 1),
        macd_line=round(macd_line, 2),
        macd_signal=round(macd_sig, 2),
        macd_hist=round(macd_hist, 2),
        macd_hist_direction=macd_dir,
        atr_14=round(atr_14, 2),
        support_7d=round(sup_7, 2),
        resistance_7d=round(res_7, 2),
        support_30d=round(sup_30, 2),
        resistance_30d=round(res_30, 2),
        oz_24h=oz_24h,
        oz_7d=oz_7d,
        mithqal_24h=mithqal_24h,
        mithqal_7d=mithqal_7d,
        reasons_ku=reasons_ku,
        generated_at=now_baghdad_str(),
    )


def format_gold_forecast_message_ku(
    report: GoldForecastReport,
    tab: str = "24h",
) -> str:
    """
    Format the Sorani Kurdish Gold Forecast report for the selected inline tab:
      - '24h': 📅 پێشبینیی ٢٤ کاتژمێر
      - '7d':  📆 پێشبینیی ٧ ڕۆژ
      - 'ta':  📊 شیکاریی تەکنیکی
    """
    active_tab = tab.lower()
    karat_labels = [
        ("GOLD_24K", "عەیارە ٢٤"),
        ("GOLD_22K", "عەیارە ٢٢"),
        ("GOLD_21K", "عەیارە ٢١"),
        ("GOLD_18K", "عەیارە ١٨"),
    ]

    if active_tab == "ta":
        rsi_state = (
            "تێربوونی کڕین (Overbought)"
            if report.rsi_14 > 70
            else "تێربوونی فرۆشتن (Oversold)"
            if report.rsi_14 < 30
            else "ئاسایی / هاوسەنگ"
        )
        macd_state = (
            "ئەرێنی و ڕوو لە بەرزبوونەوە 🟢"
            if report.macd_hist > 0
            else "نەرێنی و ڕوو لە دابەزین 🔴"
        )
        lines = [
            "📊 <b>شیکاریی تەکنیکیی نرخی زێڕ (٦٠ ڕۆژی ڕابردوو)</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"📌 <b>{report.direction_label_ku}</b>",
            f"⚡ <b>هێزی ئاماژە (Signal Strength):</b> <code>{report.strength_pct}%</code>",
            f"🌍 <b>نرخی ئێستای ئۆنسە:</b> <code>${report.current_oz_usd:,.2f}</code>",
            "━━━━━━━━━━━━━━━━━━━━",
            "📈 <b>تێکڕا جووڵاوەکان (Moving Averages):</b>",
            f"• <b>SMA-7 (٧ ڕۆژە):</b> <code>${report.sma_7:,.2f}</code>",
            f"• <b>SMA-20 (٢٠ ڕۆژە):</b> <code>${report.sma_20:,.2f}</code>",
            f"• <b>EMA-50 (٥٠ ڕۆژە):</b> <code>${report.ema_50:,.2f}</code>",
            f"• <b>لێژیی ١٤ ڕۆژە (Slope):</b> <code>{report.slope_14d:+.2f}$ / ڕۆژ</code>",
            "",
            "🎛 <b>پێوەرەکانی تەوژم و ناجێگیری:</b>",
            f"• <b>RSI-14:</b> <code>{report.rsi_14:.1f}</code> ({rsi_state})",
            f"• <b>MACD Histogram:</b> <code>{report.macd_hist:+.2f}</code> ({macd_state})",
            f"• <b>ATR-14 (جووڵەی ڕۆژانە):</b> <code>±${report.atr_14:,.2f}</code>",
            "",
            "🛡 <b>ئاستەکانی پشتیوانی و بەرگری (ئۆنسە):</b>",
            f"• <b>پشتیوانی ٧ ڕۆژە (Support):</b> <code>${report.support_7d:,.0f}</code>",
            f"• <b>بەرگری ٧ ڕۆژە (Resistance):</b> <code>${report.resistance_7d:,.0f}</code>",
            f"• <b>مەودای ٣٠ ڕۆژە:</b> <code>${report.support_30d:,.0f}</code> – <code>${report.resistance_30d:,.0f}</code>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"🕒 کاتی شیکاری: <code>{report.generated_at}</code>",
            FORECAST_DISCLAIMER_KU,
        ]
        return "\n".join(lines)

    is_7d = active_tab == "7d"
    horizon_title = (
        "📆 <b>پێشبینیی نرخی زێڕ بۆ ٧ ڕۆژی داهاتوو</b>"
        if is_7d
        else "📅 <b>پێشبینیی نرخی زێڕ بۆ ٢٤ کاتژمێری داهاتوو</b>"
    )
    oz_band = report.oz_7d if is_7d else report.oz_24h
    m_bands = report.mithqal_7d if is_7d else report.mithqal_24h

    lines = [
        horizon_title,
        "━━━━━━━━━━━━━━━━━━━━",
        f"📌 <b>{report.direction_label_ku}</b> (هێزی ئاماژە: <code>{report.strength_pct}%</code>)",
        f"🌍 <b>ئۆنسەی ئێستا:</b> <code>${report.current_oz_usd:,.2f}</code> | <b>١٠٠$:</b> <code>{format_price(report.usd_100_iqd, 'IQD')}</code>",
        "━━━━━━━━━━━━━━━━━━━━",
        "🌐 <b>پێشبینیی ئۆنسەی جیهانی (USD):</b>",
        f"• نزمترین ئاست: <code>${oz_band.low:,.0f}</code>",
        f"• <b>نرخی چاوەڕوانکراو:</b> <code>${oz_band.expected:,.0f}</code>",
        f"• بەرزترین ئاست: <code>${oz_band.high:,.0f}</code>",
        "",
        "🪙 <b>پێشبینیی نرخی مسقاڵ (٥ گرام) لە بازاڕی کوردستان:</b>",
    ]

    for code, label_ku in karat_labels:
        b = m_bands[code]
        lines.append(
            f"• <b>{label_ku}:</b> چاوەڕوانکراو <code>{format_price(b.expected, 'IQD')}</code>\n"
            f"   <i>(مەودا: {format_number(b.low)} – {format_number(b.high)} دینار)</i>"
        )

    lines.append("\n💡 <b>هۆکارەکانی ئەم پێشبینییە:</b>")
    for reason in report.reasons_ku:
        lines.append(f"• {reason}")

    lines.extend(
        [
            "━━━━━━━━━━━━━━━━━━━━",
            f"🕒 کاتی نوێکردنەوە: <code>{report.generated_at}</code>",
            FORECAST_DISCLAIMER_KU,
        ]
    )
    return "\n".join(lines)


class GoldForecastService:
    """
    Service that fetches Yahoo Finance GC=F daily candles with a 15-minute TTL cache
    and builds technical-analysis gold price forecasts.
    """

    def __init__(
        self,
        cache_ttl_seconds: int = 900,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.cache_ttl_seconds = cache_ttl_seconds
        self._client = client
        self._cached_candles: list[OhlcvCandle] = []
        self._cache_timestamp: float = 0.0

    async def fetch_historical_candles(
        self, force_refresh: bool = False
    ) -> list[OhlcvCandle]:
        """Fetch last 60 days of daily OHLCV candles for GC=F with 15-minute cache."""
        now = time.monotonic()
        if (
            not force_refresh
            and self._cached_candles
            and (now - self._cache_timestamp) < self.cache_ttl_seconds
        ):
            return self._cached_candles

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json",
        }
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=10.0)
        try:
            resp = await client.get(
                YAHOO_GOLD_CHART_URL, headers=headers, follow_redirects=True
            )
            if resp.status_code == 200:
                payload = resp.json()
                candles = parse_yahoo_chart_json(payload)
                if candles:
                    self._cached_candles = candles
                    self._cache_timestamp = now
                    return candles
        except Exception as exc:
            logger.warning("Failed to fetch Yahoo GC=F candles: %s", exc)
        finally:
            if owns_client:
                await client.aclose()

        return self._cached_candles

    async def get_forecast_report(
        self,
        usd_100_iqd: float,
        current_xau_oz: float | None = None,
        force_refresh: bool = False,
    ) -> GoldForecastReport:
        """Fetch (or use cached) candles and compute the GoldForecastReport."""
        candles = await self.fetch_historical_candles(
            force_refresh=force_refresh
        )
        return build_forecast_from_candles(
            candles=candles,
            usd_100_iqd=usd_100_iqd,
            current_oz_override=current_xau_oz,
        )
