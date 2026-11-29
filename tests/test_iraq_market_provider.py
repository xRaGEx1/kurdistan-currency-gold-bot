"""Unit tests for Kurdistan & Iraq local market HTML scrapers and 16-currency cross-rate calculations."""

from __future__ import annotations

import httpx
import pytest

from bot.config import CITY_CODES, CURRENCY_CODES, GOLD_CODES
from bot.providers.iraq_market_provider import (
    IraqMarketPriceProvider,
    calculate_all_currency_cross_rates,
    parse_borsay_kurdistan_html,
    parse_iraqsm_fx_html,
    parse_iraqsm_gold_html,
)

SAMPLE_IRAQSM_FX_HTML = """
<!DOCTYPE html>
<html>
<body>
  <h1>USD to IQD · 1,670 Iraqi dinars per dollar</h1>
  <div>100 dollars today: 167,000 Iraqi dinars · Baghdad (Kifah) market close</div>
  <div>$100 at the market = 167,000, at the official rate = 151,000</div>
  <div>Market rate | 1,670 | Official rate | 1,510</div>
</body>
</html>
"""

SAMPLE_IRAQSM_GOLD_HTML = """
<!DOCTYPE html>
<html>
<body>
  <h1>Gold price in Iraq today · 21K mithqal 855,280 IQD</h1>
  <table>
    <tr><td>24K</td><td>977,460</td><td>195,492</td></tr>
    <tr><td>22K</td><td>896,005</td><td>179,201</td></tr>
    <tr><td>21K</td><td>855,280</td><td>171,056</td></tr>
    <tr><td>18K</td><td>733,095</td><td>146,619</td></tr>
  </table>
  <div>The world ounce is $3,641</div>
</body>
</html>
"""

SAMPLE_BORSAY_KURDISTAN_HTML = """
<!DOCTYPE html>
<html>
<body>
  <div class="tgme_widget_message_text">
    169,500 هەولێر
    169,600 سلێمانی
  </div>
  <div class="tgme_widget_message_text">
    نرخی زێڕ » پێنج شەممە
    یەک ئۆنسی زێڕ=3567$
    نرخی فرۆشتن
    مسقاڵێک زێڕ عەیار 22=942,000
    مسقاڵێک زێڕ عەیار 21=900,000
    مسقاڵێک زێڕعەیار 18=772,000
  </div>
  <div class="tgme_widget_message_text">
    169,600 هەولێر
    169،700 سلێمانی
    دهۆک: 169,550
    بەغدا 167,250
    بەسرە 167,300
  </div>
</body>
</html>
"""


class TestLocalMarketScrapers:
    def test_parse_iraqsm_fx_html(self) -> None:
        parsed = parse_iraqsm_fx_html(SAMPLE_IRAQSM_FX_HTML)
        assert parsed["USD_BAGHDAD"] == pytest.approx(167000.0)
        assert parsed["USD_100"] == pytest.approx(167000.0)

    def test_parse_iraqsm_gold_html(self) -> None:
        parsed = parse_iraqsm_gold_html(SAMPLE_IRAQSM_GOLD_HTML)
        assert parsed["XAU_OZ"] == pytest.approx(3641.0)
        assert parsed["GOLD_24K"] == pytest.approx(977500.0)
        assert parsed["GOLD_22K"] == pytest.approx(896000.0)
        assert parsed["GOLD_21K"] == pytest.approx(855250.0)
        assert parsed["GOLD_18K"] == pytest.approx(733000.0)

    def test_parse_borsay_kurdistan_html(self) -> None:
        parsed = parse_borsay_kurdistan_html(SAMPLE_BORSAY_KURDISTAN_HTML)
        # Most recent post in HTML should win
        assert parsed["USD_ERBIL"] == pytest.approx(169600.0)
        assert parsed["USD_SULI"] == pytest.approx(169700.0)
        assert parsed["USD_DUHOK"] == pytest.approx(169550.0)
        assert parsed["USD_BAGHDAD"] == pytest.approx(167250.0)
        assert parsed["USD_BASRA"] == pytest.approx(167300.0)
        assert parsed["USD_100"] == pytest.approx(169600.0)
        assert parsed["GOLD_22K"] == pytest.approx(942000.0)
        assert parsed["GOLD_21K"] == pytest.approx(900000.0)
        assert parsed["GOLD_18K"] == pytest.approx(772000.0)
        assert parsed["GOLD_24K"] > parsed["GOLD_22K"]


class TestAll16CurrenciesCrossRateMath:
    def test_calculate_all_currency_cross_rates_uses_parallel_usd(self) -> None:
        # Parallel market rate: $100 = 168,000 IQD (1 USD = 1,680 IQD)
        usd_100_parallel = 168000.0
        mock_fx = {
            "USD": 1.0,
            "EUR": 0.92,
            "GBP": 0.78,
            "TRY": 34.5,
            "IRR": 665000.0,  # 66,500 Toman per USD
            "SAR": 3.75,
            "AED": 3.6725,
            "JOD": 0.709,
            "KWD": 0.307,
            "QAR": 3.64,
            "SEK": 10.6,
            "NOK": 11.0,
            "CHF": 0.88,
            "CAD": 1.40,
            "AUD": 1.54,
            "SYP": 14700.0,
        }

        cross = calculate_all_currency_cross_rates(usd_100_parallel, mock_fx)

        # Verify all 16 currencies are present and positive
        assert set(cross.keys()) == set(CURRENCY_CODES)
        for code in CURRENCY_CODES:
            assert cross[code] > 0, f"{code} has invalid rate"

        # 100 EUR = (100 / 0.92) * 1680 = 182,608.7 -> rounded to nearest 250 = 182,500
        assert cross["EUR_100"] == pytest.approx(182500.0)
        # 100 KWD = (100 / 0.307) * 1680 = 547,231 -> rounded to nearest 250 = 547,250
        assert cross["KWD_100"] == pytest.approx(547250.0)
        # 100 SAR = (100 / 3.75) * 1680 = 44,800 -> 44,750 or 44,800
        assert 44500.0 <= cross["SAR_100"] <= 45000.0
        # 100K Toman = (100,000 / 66,500) * 1680 = 2,526 -> rounded to nearest 50 = 2,550
        assert cross["TOMAN_100K"] == pytest.approx(2550.0)

    async def test_iraq_market_price_provider_end_to_end(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "iraqsm.com/en/fx" in url:
                return httpx.Response(200, text=SAMPLE_IRAQSM_FX_HTML)
            if "iraqsm.com/en/gold" in url:
                return httpx.Response(200, text=SAMPLE_IRAQSM_GOLD_HTML)
            if "t.me/s/BorsayKurdistan" in url:
                return httpx.Response(200, text=SAMPLE_BORSAY_KURDISTAN_HTML)
            if "open.er-api.com" in url:
                return httpx.Response(
                    200,
                    json={
                        "rates": {
                            "EUR": 0.92,
                            "GBP": 0.78,
                            "TRY": 34.5,
                            "IRR": 42000.0,
                            "SAR": 3.75,
                            "AED": 3.6725,
                            "JOD": 0.709,
                            "KWD": 0.307,
                            "QAR": 3.64,
                            "SEK": 10.6,
                            "NOK": 11.0,
                            "CHF": 0.88,
                            "CAD": 1.40,
                            "AUD": 1.54,
                            "SYP": 14700.0,
                        }
                    },
                )
            if "SI=F" in url or "api.gold-api.com/price/XAG" in url:
                return httpx.Response(
                    200,
                    json={
                        "chart": {
                            "result": [
                                {"meta": {"regularMarketPrice": 42.50}}
                            ]
                        },
                        "price": 42.50,
                    },
                )
            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            provider = IraqMarketPriceProvider(client=client)
            prices = await provider.fetch_prices({})

        for code in (*CITY_CODES, *CURRENCY_CODES, *GOLD_CODES):
            assert code in prices
            assert prices[code] > 0

        assert prices["USD_ERBIL"] == pytest.approx(169600.0)
        assert prices["USD_SULI"] == pytest.approx(169700.0)
        assert prices["USD_100"] == pytest.approx(169600.0)
        assert prices["XAU_OZ"] == pytest.approx(3641.0)
