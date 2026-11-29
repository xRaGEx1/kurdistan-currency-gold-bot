"""
Unit tests for:
  1. Silver price & IQD gram/mithqal math + Smart Quick-Input silver parsing + Gold/Silver ratio display.
  2. RSS XML news parser & deduplication (with mocked XML fixtures).
  3. Weekly (7d) & Monthly (30d) statistical range math and macro correlation scoring.
  4. Gemini JSON response parsing + deterministic Sorani Kurdish fallback when GEMINI_API_KEY is absent.
"""

from __future__ import annotations

import json
import httpx
import pytest

from bot.db.repository import PriceRecord
from bot.services.calculator import (
    MITHQAL_GRAMS,
    TROY_OUNCE_GRAMS,
    calculate_silver_prices,
    convert_gold,
    parse_and_calculate,
    parse_quick_input,
)
from bot.services.gold_forecast import OhlcvCandle
from bot.services.news_macro_service import (
    MacroNewsBundle,
    MacroSeriesSnapshot,
    NewsHeadline,
    deduplicate_and_rank_headlines,
    parse_rss_xml,
    summarize_macro_candles,
)
from bot.services.precious_metals_forecast import (
    BADGE_BEARISH,
    BADGE_BULLISH,
    PRECIOUS_METALS_DISCLAIMER_KU,
    PreciousMetalsForecastService,
    build_deterministic_ai_analysis,
    compute_macro_correlation_score,
    compute_metal_quant_forecast,
    format_precious_metals_forecast_ku,
    generate_gemini_or_fallback_analysis,
    parse_gemini_json_response,
)
from bot.utils.text import format_prices_message

SAMPLE_GOOGLE_NEWS_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Gold &amp; Silver Financial News</title>
    <item>
      <title>Gold prices surge as Federal Reserve signals rate cut - Reuters</title>
      <link>https://example.com/news/1</link>
      <pubDate>Sat, 28 Nov 2026 10:30:00 GMT</pubDate>
      <source url="https://www.reuters.com">Reuters</source>
    </item>
    <item>
      <title>Gold prices surge as Federal Reserve signals rate cut - Reuters</title>
      <link>https://example.com/news/1-dup</link>
      <pubDate>Sat, 28 Nov 2026 10:25:00 GMT</pubDate>
      <source url="https://www.reuters.com">Reuters</source>
    </item>
    <item>
      <title>Middle East geopolitical tensions lift safe-haven silver and gold demand - Bloomberg</title>
      <link>https://example.com/news/2</link>
      <pubDate>Sat, 28 Nov 2026 09:15:00 GMT</pubDate>
      <source url="https://www.bloomberg.com">Bloomberg</source>
    </item>
    <item>
      <title>Strong dollar and rising treasury yields pressure bullion in early trading - CNBC</title>
      <link>https://example.com/news/3</link>
      <pubDate>Fri, 27 Nov 2026 16:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


def _make_1y_candles(
    start_price: float, daily_step: float, count: int = 252
) -> list[OhlcvCandle]:
    candles: list[OhlcvCandle] = []
    for i in range(count):
        close = start_price + i * daily_step
        candles.append(
            OhlcvCandle(
                timestamp=1700000000 + i * 86400,
                open=close - daily_step * 0.4,
                high=close + abs(start_price * 0.008),
                low=close - abs(start_price * 0.008),
                close=close,
                volume=15000.0 + i * 20,
            )
        )
    return candles


class TestSilverMathAndCalculator:
    def test_calculate_silver_prices_gram_and_mithqal(self) -> None:
        xag_oz = 31.1034768  # Exactly $1.00 per gram!
        usd_100 = 165000.0  # 1 USD = 1,650 IQD

        # Unrounded: 1 gram = 1,650 IQD, 1 Mithqal (5g) = 8,250 IQD
        silver_iqd = calculate_silver_prices(
            xag_oz=xag_oz,
            usd_100=usd_100,
            round_step_gram=25,
            round_step_mithqal=50,
        )
        assert silver_iqd["SILVER_GRAM"] == pytest.approx(1650.0)
        assert silver_iqd["SILVER_MITHQAL"] == pytest.approx(8250.0)

    def test_convert_silver_and_smart_quick_input(self) -> None:
        prices = {
            "USD_100": 165000.0,  # 1 USD = 1,650 IQD
            "XAG_OZ": 32.0,
            "SILVER_GRAM": 1700.0,
            "SILVER_MITHQAL": 8500.0,
        }

        # Test Smart Quick-Input for Kurdish & English silver queries
        i1 = parse_quick_input("١٠ مسقاڵ زیو")
        assert i1 is not None
        assert i1.asset_code == "SILVER_MITHQAL"
        assert i1.amount == pytest.approx(10.0)
        assert i1.unit_or_mode == "mithqal"

        i2 = parse_quick_input("١٠٠ گرام زیو")
        assert i2 is not None
        assert i2.asset_code == "SILVER_GRAM"
        assert i2.amount == pytest.approx(100.0)
        assert i2.unit_or_mode == "gram"

        i3 = parse_quick_input("50g silver")
        assert i3 is not None
        assert i3.asset_code == "SILVER_GRAM"
        assert i3.amount == pytest.approx(50.0)

        i4 = parse_quick_input("٢ ئۆنسە زیو")
        assert i4 is not None
        assert i4.asset_code == "XAG_OZ"
        assert i4.amount == pytest.approx(2.0)
        assert i4.unit_or_mode == "ounce"

        res = parse_and_calculate("١٠ مسقاڵ زیو", prices=prices)
        assert res is not None
        assert res.value_iqd == pytest.approx(85000.0)
        assert res.value_usd == pytest.approx(85000.0 / 1650.0)

        res_gram = convert_gold("SILVER_GRAM", 20.0, unit="gram", prices=prices)
        assert res_gram.value_iqd == pytest.approx(34000.0)

    def test_gold_silver_ratio_displayed_in_prices_message(self) -> None:
        prices_dict = {
            "USD_100": PriceRecord("USD_100", "currency", 168000.0, 168000.0, "IQD", "api", "2026-11-28 12:00:00"),
            "XAU_OZ": PriceRecord("XAU_OZ", "gold", 3600.0, 3600.0, "USD", "api", "2026-11-28 12:00:00"),
            "GOLD_21K": PriceRecord("GOLD_21K", "gold", 850000.0, 850000.0, "IQD", "api", "2026-11-28 12:00:00"),
            "XAG_OZ": PriceRecord("XAG_OZ", "gold", 45.0, 45.0, "USD", "api", "2026-11-28 12:00:00"),
            "SILVER_GRAM": PriceRecord("SILVER_GRAM", "gold", 2425.0, 2425.0, "IQD", "api", "2026-11-28 12:00:00"),
            "SILVER_MITHQAL": PriceRecord("SILVER_MITHQAL", "gold", 12100.0, 12100.0, "IQD", "api", "2026-11-28 12:00:00"),
        }
        msg = format_prices_message(prices_dict, filter_category="gold")
        assert "ڕێژەی زێڕ بۆ زیو" in msg
        assert "80.0" in msg  # 3600 / 45 = 80.0
        assert "مسقاڵێک زیو" in msg


class TestRssNewsParserAndDeduplication:
    def test_parse_rss_xml_and_deduplicate(self) -> None:
        parsed = parse_rss_xml(SAMPLE_GOOGLE_NEWS_RSS_XML)
        assert len(parsed) == 4

        # First item should have trailing " - Reuters" stripped from title and source="Reuters"
        assert parsed[0].title == "Gold prices surge as Federal Reserve signals rate cut"
        assert parsed[0].source == "Reuters"
        assert "2026-11-28" in parsed[0].pub_date

        # Third unique item had no <source> tag, so source should be extracted from " - CNBC"
        assert parsed[3].source == "CNBC"
        assert parsed[3].title == "Strong dollar and rising treasury yields pressure bullion in early trading"

        # Deduplication should collapse the 2 identical Reuters headlines into 1
        deduped = deduplicate_and_rank_headlines(parsed, limit=10)
        assert len(deduped) == 3
        assert deduped[0].source == "Reuters"
        assert deduped[1].source == "Bloomberg"
        assert deduped[2].source == "CNBC"


class TestQuantitativeWeeklyAndMonthlyForecast:
    def test_macro_correlation_scoring(self) -> None:
        dxy_falling = MacroSeriesSnapshot("DXY", 102.5, -1.2, "falling")
        us10y_falling = MacroSeriesSnapshot("US10Y", 4.1, -2.5, "falling")
        oil_rising = MacroSeriesSnapshot("OIL", 74.0, 3.1, "rising")

        bull_macro = compute_macro_correlation_score(
            "silver", dxy_falling, us10y_falling, oil_rising, gold_silver_ratio=88.0
        )
        assert bull_macro > 20.0

        dxy_rising = MacroSeriesSnapshot("DXY", 106.8, 1.5, "rising")
        us10y_rising = MacroSeriesSnapshot("US10Y", 4.6, 3.0, "rising")
        bear_macro = compute_macro_correlation_score(
            "gold", dxy_rising, us10y_rising, None, gold_silver_ratio=75.0
        )
        assert bear_macro <= -20.0

    def test_weekly_7d_and_monthly_30d_ranges_gold_and_silver(self) -> None:
        gold_candles = _make_1y_candles(3100.0, 2.2, count=252)
        silver_candles = _make_1y_candles(28.0, 0.03, count=252)
        usd_100 = 169000.0

        g_quant = compute_metal_quant_forecast(
            metal="gold",
            candles=gold_candles,
            usd_100_iqd=usd_100,
            current_oz_override=3650.0,
        )
        assert g_quant.direction == "BULLISH"
        assert g_quant.sma_200 > 0
        assert (
            g_quant.weekly_oz_usd.bearish
            < g_quant.weekly_oz_usd.base
            < g_quant.weekly_oz_usd.bullish
        )
        assert (
            g_quant.monthly_oz_usd.bearish
            < g_quant.monthly_oz_usd.base
            < g_quant.monthly_oz_usd.bullish
        )
        # Monthly volatility span must be wider than weekly span
        weekly_span = g_quant.weekly_oz_usd.bullish - g_quant.weekly_oz_usd.bearish
        monthly_span = g_quant.monthly_oz_usd.bullish - g_quant.monthly_oz_usd.bearish
        assert monthly_span > weekly_span

        # Check local Kurdistan IQD Mithqal targets (21K & 18K)
        w21 = g_quant.weekly_local_iqd["GOLD_21K"]
        assert w21.bearish < w21.base < w21.bullish

        s_quant = compute_metal_quant_forecast(
            metal="silver",
            candles=silver_candles,
            usd_100_iqd=usd_100,
            current_oz_override=42.0,
            gold_silver_ratio=86.9,
        )
        assert (
            s_quant.weekly_oz_usd.bearish
            < s_quant.weekly_oz_usd.base
            < s_quant.weekly_oz_usd.bullish
        )
        w_sm = s_quant.weekly_local_iqd["SILVER_MITHQAL"]
        w_sg = s_quant.weekly_local_iqd["SILVER_GRAM"]
        assert w_sm.bearish < w_sm.base < w_sm.bullish
        assert w_sg.bearish < w_sg.base < w_sg.bullish


class TestGeminiAiAndDeterministicFallback:
    async def test_deterministic_fallback_when_gemini_key_absent(self) -> None:
        headlines = deduplicate_and_rank_headlines(
            parse_rss_xml(SAMPLE_GOOGLE_NEWS_RSS_XML)
        )
        bundle = MacroNewsBundle(
            gold_candles=_make_1y_candles(3200.0, 2.0, 252),
            silver_candles=_make_1y_candles(30.0, 0.04, 252),
            dxy=MacroSeriesSnapshot("DXY", 103.2, -0.8, "falling"),
            us10y=MacroSeriesSnapshot("US10Y", 4.2, -1.1, "falling"),
            oil=MacroSeriesSnapshot("OIL", 72.5, 1.4, "rising"),
            headlines=headlines,
        )
        g_quant = compute_metal_quant_forecast("gold", bundle.gold_candles, 169000.0)
        s_quant = compute_metal_quant_forecast("silver", bundle.silver_candles, 169000.0)

        narrative = await generate_gemini_or_fallback_analysis(
            gold_quant=g_quant,
            silver_quant=s_quant,
            bundle=bundle,
            gemini_api_key="",  # Empty key -> must use deterministic fallback
        )
        assert narrative.used_gemini is False
        assert len(narrative.gold_summary) > 30
        assert len(narrative.silver_summary) > 30
        assert len(narrative.event_impacts) == 3
        assert narrative.event_impacts[0].source == "Reuters"
        assert narrative.event_impacts[0].impact_badge == BADGE_BULLISH
        assert narrative.event_impacts[2].source == "CNBC"
        assert narrative.event_impacts[2].impact_badge == BADGE_BEARISH

    async def test_gemini_json_parsing_with_mock_api(self) -> None:
        headlines = deduplicate_and_rank_headlines(
            parse_rss_xml(SAMPLE_GOOGLE_NEWS_RSS_XML)
        )
        bundle = MacroNewsBundle(
            gold_candles=_make_1y_candles(3200.0, 2.0, 252),
            silver_candles=_make_1y_candles(30.0, 0.04, 252),
            headlines=headlines,
        )
        g_quant = compute_metal_quant_forecast("gold", bundle.gold_candles, 169000.0)
        s_quant = compute_metal_quant_forecast("silver", bundle.silver_candles, 169000.0)

        mock_gemini_json = {
            "gold_summary": "ئاراستەی زێڕ بۆ هەفتە و مانگی داهاتوو بەرزبوونەوەیە بەهۆی کەمبوونەوەی سوودی بانکی.",
            "silver_summary": "زیو هاوشانی زێڕ و زیادبوونی خواستی پیشەسازی ڕوو لە بەرزبوونەوەیە.",
            "event_impacts": [
                {
                    "headline_title": headlines[0].title,
                    "source": headlines[0].source,
                    "pub_date": headlines[0].pub_date,
                    "summary_ku": "ئاماژەکانی بانکی ناوەندیی ئەمریکا بۆ کەمکردنەوەی سوود پاڵپشتیی زێڕ دەکات.",
                    "impact_badge": BADGE_BULLISH,
                }
            ],
            "risk_factors": [
                "بەرزبوونەوەی کتوپڕی پێنوێنی دۆلار لە بۆرسەی جیهانی."
            ],
        }

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": json.dumps(mock_gemini_json, ensure_ascii=False)}
                                ]
                            }
                        }
                    ]
                },
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            narrative = await generate_gemini_or_fallback_analysis(
                gold_quant=g_quant,
                silver_quant=s_quant,
                bundle=bundle,
                gemini_api_key="AIza_fake_test_key",
                gemini_model="gemini-2.5-flash",
                client=client,
            )

        assert narrative.used_gemini is True
        assert "بەرزبوونەوەیە" in narrative.gold_summary
        assert narrative.event_impacts[0].source == "Reuters"

    async def test_full_service_and_all_4_sorani_tabs(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "news.google.com" in url:
                return httpx.Response(200, text=SAMPLE_GOOGLE_NEWS_RSS_XML)
            # Yahoo Finance chart mock
            base = 3500.0 if "GC=F" in url else 38.0 if "SI=F" in url else 103.5
            timestamps = [1700000000 + i * 86400 for i in range(95)]
            closes = [base + i * (base * 0.001) for i in range(95)]
            return httpx.Response(
                200,
                json={
                    "chart": {
                        "result": [
                            {
                                "timestamp": timestamps,
                                "indicators": {
                                    "quote": [
                                        {
                                            "open": closes,
                                            "high": [c * 1.006 for c in closes],
                                            "low": [c * 0.994 for c in closes],
                                            "close": closes,
                                            "volume": [1000 for _ in closes],
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                },
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            svc = PreciousMetalsForecastService(
                gemini_api_key="", client=client
            )
            report = await svc.get_forecast_report(
                usd_100_iqd=169000.0,
                current_xau_oz=3640.0,
                current_xag_oz=42.0,
            )

        for tab in ("gold", "silver", "news", "macro"):
            formatted = format_precious_metals_forecast_ku(report, tab=tab)
            assert PRECIOUS_METALS_DISCLAIMER_KU in formatted
