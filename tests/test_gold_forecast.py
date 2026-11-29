"""Unit tests for Gold Price Forecast & Technical Analysis indicators (RSI, SMA, EMA, MACD, ATR)."""

from __future__ import annotations

import httpx
import pytest

from bot.services.gold_forecast import (
    FORECAST_DISCLAIMER_KU,
    GoldForecastService,
    OhlcvCandle,
    build_forecast_from_candles,
    compute_atr,
    compute_ema,
    compute_linear_regression_slope,
    compute_macd,
    compute_rsi,
    compute_sma,
    compute_support_resistance,
    format_gold_forecast_message_ku,
    parse_yahoo_chart_json,
)


def _make_trend_candles(
    start_price: float, daily_step: float, count: int = 60
) -> list[OhlcvCandle]:
    candles: list[OhlcvCandle] = []
    for i in range(count):
        close = start_price + i * daily_step
        candles.append(
            OhlcvCandle(
                timestamp=1700000000 + i * 86400,
                open=close - daily_step * 0.5,
                high=close + 15.0,
                low=close - 15.0,
                close=close,
                volume=1000.0 + i * 10,
            )
        )
    return candles


class TestTechnicalIndicators:
    def test_sma_ema_and_slope(self) -> None:
        series = [float(100 + i * 2) for i in range(30)]
        assert compute_sma(series, 7) == pytest.approx(
            sum(series[-7:]) / 7.0
        )
        assert compute_ema(series, 10) > compute_sma(series[:10], 10)
        assert compute_linear_regression_slope(series, 14) == pytest.approx(
            2.0
        )

    def test_rsi_bullish_and_bearish(self) -> None:
        uptrend = [2500.0 + i * 5.0 for i in range(25)]
        downtrend = [2700.0 - i * 5.0 for i in range(25)]
        alternating = [2600.0 + (5.0 if i % 2 == 0 else -5.0) for i in range(30)]

        assert compute_rsi(uptrend, 14) > 80.0
        assert compute_rsi(downtrend, 14) < 20.0
        assert 40.0 <= compute_rsi(alternating, 14) <= 60.0

    def test_macd_and_atr_and_support_resistance(self) -> None:
        candles = _make_trend_candles(2600.0, 4.0, count=60)
        closes = [c.close for c in candles]

        macd_line, sig_line, hist, direction = compute_macd(closes)
        assert macd_line > 0
        assert sig_line > 0

        atr = compute_atr(candles, 14)
        assert atr == pytest.approx(30.0, rel=0.1)

        sup_7, res_7, sup_30, res_30 = compute_support_resistance(candles)
        assert sup_30 < sup_7 < res_7 <= res_30


class TestGoldForecastEngine:
    def test_bullish_and_bearish_forecast_generation(self) -> None:
        bull_candles = _make_trend_candles(3200.0, 6.0, count=60)
        bull_report = build_forecast_from_candles(
            bull_candles, usd_100_iqd=169000.0
        )
        assert bull_report.direction == "BULLISH"
        assert "🟢" in bull_report.direction_label_ku
        assert 50 <= bull_report.strength_pct <= 100
        assert (
            bull_report.oz_24h.low
            <= bull_report.oz_24h.expected
            <= bull_report.oz_24h.high
        )
        assert (
            bull_report.oz_7d.low
            <= bull_report.oz_7d.expected
            <= bull_report.oz_7d.high
        )
        for k_code in ("GOLD_18K", "GOLD_21K", "GOLD_22K", "GOLD_24K"):
            band_24 = bull_report.mithqal_24h[k_code]
            assert band_24.low <= band_24.expected <= band_24.high

        bear_candles = _make_trend_candles(3600.0, -6.0, count=60)
        bear_report = build_forecast_from_candles(
            bear_candles, usd_100_iqd=169000.0
        )
        assert bear_report.direction == "BEARISH"
        assert "🔴" in bear_report.direction_label_ku

    def test_format_gold_forecast_message_all_tabs(self) -> None:
        candles = _make_trend_candles(3400.0, 3.0, count=60)
        report = build_forecast_from_candles(candles, usd_100_iqd=169000.0)

        for tab in ("24h", "7d", "ta"):
            msg = format_gold_forecast_message_ku(report, tab=tab)
            assert FORECAST_DISCLAIMER_KU in msg
            assert report.direction_label_ku in msg

    async def test_yahoo_chart_parser_and_service_caching(self) -> None:
        call_count = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            timestamps = [1700000000 + i * 86400 for i in range(40)]
            closes = [3500.0 + i * 2.5 for i in range(40)]
            payload = {
                "chart": {
                    "result": [
                        {
                            "timestamp": timestamps,
                            "indicators": {
                                "quote": [
                                    {
                                        "open": [c - 3.0 for c in closes],
                                        "high": [c + 12.0 for c in closes],
                                        "low": [c - 10.0 for c in closes],
                                        "close": closes,
                                        "volume": [10000 for _ in closes],
                                    }
                                ]
                            },
                        }
                    ]
                }
            }
            return httpx.Response(200, json=payload)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            service = GoldForecastService(cache_ttl_seconds=900, client=client)
            r1 = await service.get_forecast_report(
                usd_100_iqd=169000.0, current_xau_oz=3640.0
            )
            r2 = await service.get_forecast_report(
                usd_100_iqd=169000.0, current_xau_oz=3640.0
            )

        assert call_count == 1  # Second call served from 15-minute cache
        assert r1.current_oz_usd == pytest.approx(3640.0)
        assert r2.mithqal_24h["GOLD_21K"].expected > 700000.0
