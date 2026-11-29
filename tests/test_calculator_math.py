"""Unit tests for Gold Mithqal formula, currency conversions, and price providers."""

from __future__ import annotations

import httpx
import pytest

from bot.providers.market_provider import (
    FallbackSeedProvider,
    GlobalApiPriceProvider,
)
from bot.services.calculator import (
    MITHQAL_GRAMS,
    TROY_OUNCE_GRAMS,
    calculate_mithqal_prices,
    convert_currency,
    convert_gold,
)


class TestMithqalAndConversionMath:
    def test_calculate_mithqal_prices_formula(self) -> None:
        xau_oz = 2650.0  # USD per troy ounce
        usd_100 = 150000.0  # 1,500 IQD per 1 USD

        # Exact unrounded expectation
        mithqal_24k_exact = (xau_oz / TROY_OUNCE_GRAMS) * MITHQAL_GRAMS * 1500.0
        mithqal_21k_exact = mithqal_24k_exact * (21.0 / 24.0)
        mithqal_18k_exact = mithqal_24k_exact * (18.0 / 24.0)

        unrounded = calculate_mithqal_prices(xau_oz, usd_100, round_step=1)
        assert unrounded["GOLD_24K"] == pytest.approx(round(mithqal_24k_exact))
        assert unrounded["GOLD_21K"] == pytest.approx(round(mithqal_21k_exact))
        assert unrounded["GOLD_18K"] == pytest.approx(round(mithqal_18k_exact))

        # Default 250 IQD step rounding
        rounded = calculate_mithqal_prices(xau_oz, usd_100, round_step=250)
        for code in ("GOLD_18K", "GOLD_21K", "GOLD_22K", "GOLD_24K"):
            assert rounded[code] % 250 == 0
        assert (
            rounded["GOLD_18K"]
            < rounded["GOLD_21K"]
            < rounded["GOLD_22K"]
            < rounded["GOLD_24K"]
        )

    def test_convert_currency_foreign_to_iqd_and_back(self) -> None:
        prices = {
            "USD_100": 150000.0,  # 1 USD = 1,500 IQD
            "EUR_100": 165000.0,  # 1 EUR = 1,650 IQD
            "TOMAN_100K": 2500.0,  # 100,000 Toman = 2,500 IQD
        }

        # 250 USD -> 375,000 IQD
        usd_res = convert_currency(
            "USD_100", 250.0, mode="foreign_to_iqd", prices=prices
        )
        assert usd_res.value_iqd == pytest.approx(375000.0)
        assert usd_res.value_usd == pytest.approx(250.0)

        # 150,000 IQD -> 100 USD
        iqd_res = convert_currency(
            "USD_100", 150000.0, mode="iqd_to_foreign", prices=prices
        )
        assert iqd_res.value_iqd == pytest.approx(150000.0)
        assert iqd_res.value_usd == pytest.approx(100.0)
        assert iqd_res.converted_foreign_amount == pytest.approx(100.0)

        # 1,000,000 Toman (10 x 100K) -> 25,000 IQD
        toman_res = convert_currency(
            "TOMAN_100K", 1_000_000.0, mode="foreign_to_iqd", prices=prices
        )
        assert toman_res.value_iqd == pytest.approx(25000.0)
        assert toman_res.value_usd == pytest.approx(25000.0 / 1500.0)

    def test_convert_gold_mithqal_gram_and_ounce(self) -> None:
        prices = {
            "USD_100": 150000.0,  # 1 USD = 1,500 IQD
            "GOLD_21K": 550000.0,  # 1 Mithqal (5g) = 550,000 IQD -> 1g = 110,000 IQD
            "XAU_OZ": 2600.0,
        }

        # 2.5 Mithqals of 21K -> 1,375,000 IQD
        m_res = convert_gold("GOLD_21K", 2.5, unit="mithqal", prices=prices)
        assert m_res.value_iqd == pytest.approx(1375000.0)
        assert m_res.value_usd == pytest.approx(1375000.0 / 1500.0)

        # 10 Grams of 21K (= 2 Mithqals) -> 1,100,000 IQD
        g_res = convert_gold("GOLD_21K", 10.0, unit="gram", prices=prices)
        assert g_res.value_iqd == pytest.approx(1100000.0)

        # 2 Ounces of XAU_OZ -> $5,200 = 7,800,000 IQD
        oz_res = convert_gold("XAU_OZ", 2.0, unit="ounce", prices=prices)
        assert oz_res.value_usd == pytest.approx(5200.0)
        assert oz_res.value_iqd == pytest.approx(7800000.0)


class TestPriceProviders:
    async def test_fallback_seed_provider(self) -> None:
        provider = FallbackSeedProvider()
        prices = await provider.fetch_prices({})
        assert "USD_100" in prices
        assert "GOLD_21K" in prices
        assert prices["USD_100"] > 0

    async def test_global_api_provider_with_mock_transport(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "goldapi.io" in url or "gold-api.com" in url:
                return httpx.Response(200, json={"price": 2700.0})
            if "open.er-api.com" in url:
                return httpx.Response(
                    200,
                    json={"rates": {"EUR": 0.92, "GBP": 0.78, "TRY": 34.0}},
                )
            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            provider = GlobalApiPriceProvider(
                gold_api_key="test_key", client=client
            )
            updated = await provider.fetch_prices({"USD_100": 150000.0})

        assert updated["XAU_OZ"] == pytest.approx(2700.0)
        expected_mithqals = calculate_mithqal_prices(2700.0, 150000.0)
        assert updated["GOLD_21K"] == pytest.approx(
            expected_mithqals["GOLD_21K"]
        )
        assert updated["EUR_100"] > 150000.0
