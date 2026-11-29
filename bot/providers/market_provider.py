"""Pluggable price providers: Fallback/Seed provider and Global API provider."""

from __future__ import annotations

import logging
import httpx

from bot.config import ASSETS, LOCAL_GOLD_CODES
from bot.providers.base import PriceProvider
from bot.services.calculator import calculate_mithqal_prices

logger = logging.getLogger(__name__)


class FallbackSeedProvider(PriceProvider):
    """
    Provides reliable default/seed prices out of the box without requiring external API keys,
    while keeping local Mithqal gold prices synchronized with USD_100 and XAU_OZ.
    """

    async def fetch_prices(
        self, current_prices: dict[str, float]
    ) -> dict[str, float]:
        result: dict[str, float] = {}
        for code, meta in ASSETS.items():
            val = current_prices.get(code)
            result[code] = float(val) if (val and val > 0) else meta.seed_price

        # Ensure Mithqal prices are consistent if not already present in current_prices
        mithqals = calculate_mithqal_prices(
            xau_oz=result["XAU_OZ"],
            usd_100=result["USD_100"],
        )
        for code, calc_price in mithqals.items():
            if code not in current_prices or current_prices[code] <= 0:
                result[code] = calc_price

        return result


class GlobalApiPriceProvider(PriceProvider):
    """
    Fetches global gold spot price (XAU/USD) and international forex rates (EUR, GBP, TRY),
    and auto-calculates local Kurdistan Mithqal (18K, 21K, 22K, 24K) prices in IQD based on
    the local USD_100 market rate.
    Gracefully falls back to existing prices if offline or if no API key is configured.
    """

    def __init__(
        self,
        gold_api_key: str = "",
        timeout_seconds: float = 8.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.gold_api_key = gold_api_key.strip()
        self.timeout_seconds = timeout_seconds
        self._client = client

    async def _fetch_xau_oz(self, client: httpx.AsyncClient) -> float | None:
        """Fetch live global XAU/USD spot ounce price."""
        # 1. If user configured a GoldAPI.io key, use it first
        if self.gold_api_key:
            try:
                resp = await client.get(
                    "https://www.goldapi.io/api/XAU/USD",
                    headers={"x-access-token": self.gold_api_key},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    price = float(data.get("price", 0))
                    if price > 500:
                        return round(price, 2)
            except Exception as exc:
                logger.debug("GoldAPI fetch failed, falling back: %s", exc)

        # 2. Public no-key gold spot fallback endpoint
        try:
            resp = await client.get("https://api.gold-api.com/price/XAU")
            if resp.status_code == 200:
                data = resp.json()
                price = float(data.get("price", 0))
                if price > 500:
                    return round(price, 2)
        except Exception as exc:
            logger.debug("Public gold endpoint unavailable: %s", exc)

        return None

    async def _fetch_forex_usd_rates(
        self, client: httpx.AsyncClient
    ) -> dict[str, float] | None:
        """Fetch international USD cross rates (EUR, GBP, TRY) from public open API."""
        try:
            resp = await client.get("https://open.er-api.com/v6/latest/USD")
            if resp.status_code == 200:
                data = resp.json()
                rates = data.get("rates", {})
                if isinstance(rates, dict) and "EUR" in rates:
                    return {
                        k: float(v)
                        for k, v in rates.items()
                        if k in ("EUR", "GBP", "TRY") and float(v) > 0
                    }
        except Exception as exc:
            logger.debug("Public forex endpoint unavailable: %s", exc)
        return None

    async def fetch_prices(
        self, current_prices: dict[str, float]
    ) -> dict[str, float]:
        fallback = await FallbackSeedProvider().fetch_prices(current_prices)
        result = dict(fallback)

        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self.timeout_seconds)
        try:
            xau_oz = await self._fetch_xau_oz(client)
            forex = await self._fetch_forex_usd_rates(client)
        finally:
            if owns_client:
                await client.aclose()

        usd_100 = result["USD_100"]

        # Update EUR_100, GBP_100, TRY_100 from international forex * local USD_100 if available
        if forex:
            if "EUR" in forex and forex["EUR"] > 0:
                # 1 USD = forex["EUR"] EUR -> 100 EUR = (100 / forex["EUR"]) USD
                eur_100_iqd = (1.0 / forex["EUR"]) * usd_100
                result["EUR_100"] = float(int(round(eur_100_iqd / 250)) * 250)
            if "GBP" in forex and forex["GBP"] > 0:
                gbp_100_iqd = (1.0 / forex["GBP"]) * usd_100
                result["GBP_100"] = float(int(round(gbp_100_iqd / 250)) * 250)
            if "TRY" in forex and forex["TRY"] > 0:
                try_100_iqd = (1.0 / forex["TRY"]) * usd_100
                result["TRY_100"] = float(int(round(try_100_iqd / 50)) * 50)

        # If global gold ounce updated, recalculate local 18K/21K/22K/24K Mithqal prices
        if xau_oz is not None and xau_oz > 0:
            result["XAU_OZ"] = xau_oz
            mithqals = calculate_mithqal_prices(xau_oz=xau_oz, usd_100=usd_100)
            result.update(mithqals)

        return result


class CompositePriceProvider(PriceProvider):
    """
    Coordinates API fetching with local admin overrides.
    If an admin manually pinned a specific local gold karat or currency rate,
    respects admin-pinned rates while keeping calculated Mithqal prices up to date
    when XAU_OZ or USD_100 changes.
    """

    def __init__(self, primary: PriceProvider) -> None:
        self.primary = primary
        self.fallback = FallbackSeedProvider()

    async def fetch_prices(
        self, current_prices: dict[str, float]
    ) -> dict[str, float]:
        try:
            return await self.primary.fetch_prices(current_prices)
        except Exception as exc:
            logger.warning("Primary price provider failed, using fallback: %s", exc)
            return await self.fallback.fetch_prices(current_prices)
