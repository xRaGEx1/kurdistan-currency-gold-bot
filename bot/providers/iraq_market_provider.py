"""
Multi-source live Kurdistan & Iraq local parallel-market price provider.

Sources (in priority/merge order):
  1. Optional custom LOCAL_FX_API_URL / LOCAL_FX_API_KEY (if configured in .env).
  2. Iraq Stock/Market Portal (https://iraqsm.com/en/fx & https://iraqsm.com/en/gold)
     for live Baghdad (Kifah) parallel market USD rate, global gold ounce, and Iraqi gold karats.
  3. Public Telegram web preview (https://t.me/s/BorsayKurdistan) for live Erbil & Sulaymaniyah
     100 USD bazaar rates and Kurdistan Gold Syndicate Mithqal prices (24K, 22K, 21K, 18K).
  4. Global USD FX ratios (https://open.er-api.com/v6/latest/USD) multiplied by the live
     Kurdistan/Iraq parallel market USD_100 rate to price all 16 currencies in real bazaar IQD.
"""

from __future__ import annotations

import logging
import re
from bs4 import BeautifulSoup
import httpx

from bot.config import ASSETS, CURRENCY_CODES
from bot.providers.base import PriceProvider
from bot.services.calculator import (
    calculate_mithqal_prices,
    calculate_silver_prices,
)
from bot.utils.text import normalize_digits

logger = logging.getLogger(__name__)

DEFAULT_BROWSER_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ku;q=0.8,ar;q=0.7",
}


def _clean_num(raw: str) -> float | None:
    """Convert normalized numeric string (handling commas or dot-thousands) to float."""
    s = normalize_digits(raw).strip()
    s = re.sub(r"[,\s_]+", "", s)
    # Handle 6-digit numbers written with a dot separator like '169.600' -> 169600
    if re.match(r"^\d{3}\.\d{3}$", s):
        s = s.replace(".", "")
    try:
        val = float(s)
        return val if val > 0 else None
    except ValueError:
        return None


def _normalize_usd_100(val: float) -> float | None:
    """
    Normalize a USD/IQD rate to the Kurdistan/Iraq 100-USD standard (e.g. 167,000 IQD).
    Accepts either 1-USD rate (1,300 .. 2,500) or 100-USD rate (130,000 .. 250,000).
    Rejects official CBI rate (1,310 / 1,320) unless > 1,350.
    """
    if 1350.0 <= val <= 3000.0:
        return round(val * 100.0)
    if 135000.0 <= val <= 300000.0:
        return round(val)
    return None


def parse_iraqsm_fx_html(html: str) -> dict[str, float]:
    """
    Parse https://iraqsm.com/en/fx HTML for Baghdad (Kifah) parallel market USD rate
    and any available governorate rates.
    """
    if not html:
        return {}

    soup = BeautifulSoup(html, "html.parser")
    text = normalize_digits(soup.get_text(" | ", strip=True))
    extracted: dict[str, float] = {}

    # 1. Look for explicit 100-dollar market statements:
    # e.g., "100 dollars today: 167,000 Iraqi dinars" or "$100 at the market = 167,000"
    m_100 = re.search(
        r"(?:100\s+dollars\s+today:\s*|\$100\s+at\s+the\s+market\s*=\s*)([\d,]{6,8})",
        text,
        flags=re.IGNORECASE,
    )
    if m_100:
        val = _clean_num(m_100.group(1))
        norm = _normalize_usd_100(val) if val else None
        if norm:
            extracted["USD_BAGHDAD"] = norm

    # 2. Fallback: look for per-dollar Kifah rate:
    # e.g., "USD to IQD · 1,670 Iraqi dinars per dollar" or "Market rate | 1,670"
    if "USD_BAGHDAD" not in extracted:
        m_1 = re.search(
            r"(?:USD\s+to\s+IQD\s*[·|:-]\s*|Market\s+rate\s*\|\s*|One\s+dollar\s*\|\s*\$100\s*\|\s*)([\d,]{4,6})",
            text,
            flags=re.IGNORECASE,
        )
        if m_1:
            val = _clean_num(m_1.group(1))
            norm = _normalize_usd_100(val) if val else None
            if norm:
                extracted["USD_BAGHDAD"] = norm

    # 3. Check province table rows if populated (non-zero)
    city_map = {
        r"Harthiya\s*·\s*Baghdad": "USD_BAGHDAD",
        r"Basra": "USD_BASRA",
        r"Erbil": "USD_ERBIL",
        r"Sulaymaniyah": "USD_SULI",
        r"Duhok": "USD_DUHOK",
    }
    for pattern, code in city_map.items():
        m_city = re.search(
            rf"{pattern}\s*\|\s*([\d,]{{4,8}})", text, flags=re.IGNORECASE
        )
        if m_city:
            val = _clean_num(m_city.group(1))
            norm = _normalize_usd_100(val) if val else None
            if norm:
                extracted[code] = norm

    if "USD_BAGHDAD" in extracted and "USD_100" not in extracted:
        extracted["USD_100"] = extracted["USD_BAGHDAD"]

    return extracted


def parse_iraqsm_gold_html(html: str) -> dict[str, float]:
    """
    Parse https://iraqsm.com/en/gold HTML for global gold ounce (XAU_OZ) and
    local 24K, 22K, 21K, 18K Mithqal prices in IQD.
    """
    if not html:
        return {}

    soup = BeautifulSoup(html, "html.parser")
    text = normalize_digits(soup.get_text(" | ", strip=True))
    extracted: dict[str, float] = {}

    # 1. Extract World Ounce in USD (e.g., "The world ounce is | $3,641" or "Sell | $ | 3,641")
    m_oz = re.search(
        r"(?:world\s+ounce\s+is\s*(?:\|\s*)?\$\s*|Sell\s*\|\s*\$\s*\|\s*)([\d,]{4,8}(?:\.\d+)?)",
        text,
        flags=re.IGNORECASE,
    )
    if m_oz:
        oz_val = _clean_num(m_oz.group(1))
        if oz_val and 1500.0 <= oz_val <= 15000.0:
            extracted["XAU_OZ"] = round(oz_val, 2)

    # 2. Extract 24K, 22K, 21K, 18K Mithqal prices from table (e.g., "24K | 977,460 | 195,492")
    karat_map = {
        "24": "GOLD_24K",
        "22": "GOLD_22K",
        "21": "GOLD_21K",
        "18": "GOLD_18K",
    }
    for k_str, code in karat_map.items():
        m_k = re.search(rf"\b{k_str}K\s*\|\s*([\d,]{{6,9}})\b", text)
        if m_k:
            val = _clean_num(m_k.group(1))
            if val and 300000.0 <= val <= 3000000.0:
                extracted[code] = float(int(round(val / 250.0)) * 250)

    # Fallback headline for 21K mithqal: "21K mithqal 855,280 IQD"
    if "GOLD_21K" not in extracted:
        m_21 = re.search(
            r"21K\s+mithqal\s+([\d,]{6,9})\s+IQD", text, flags=re.IGNORECASE
        )
        if m_21:
            val = _clean_num(m_21.group(1))
            if val and 300000.0 <= val <= 3000000.0:
                extracted["GOLD_21K"] = float(int(round(val / 250.0)) * 250)

    return extracted


def parse_borsay_kurdistan_html(html: str) -> dict[str, float]:
    """
    Parse public Telegram web preview https://t.me/s/BorsayKurdistan posts for
    Kurdistan market 100 USD rates (Erbil, Sulaymaniyah, Duhok, Baghdad, Basra),
    Kurdistan Gold Syndicate Mithqal prices (24K, 22K, 21K, 18K), and local currencies.
    """
    if not html:
        return {}

    soup = BeautifulSoup(html, "html.parser")
    post_nodes = soup.select(".tgme_widget_message_text")
    if not post_nodes:
        # Also allow passing plain text or simplified HTML in tests
        texts = [html]
    else:
        texts = [node.get_text("\n", strip=True) for node in post_nodes]

    extracted: dict[str, float] = {}

    city_patterns: list[tuple[str, str]] = [
        (r"(?:هەولێر|هولير|اربيل|أربيل|erbil)", "USD_ERBIL"),
        (r"(?:سلێمانی|سليماني|سليمانية|sulaymaniyah|suli)", "USD_SULI"),
        (r"(?:دهۆک|دهوك|duhok)", "USD_DUHOK"),
        (r"(?:بەغدا|بەغداد|بغداد|کیفاح|الكفاح|baghdad)", "USD_BAGHDAD"),
        (r"(?:بەسرە|بەسڕە|بصرة|البصرة|basra)", "USD_BASRA"),
    ]

    for raw_post in texts:
        post = normalize_digits(raw_post)

        # 1. Check City 100 USD rates (both "<number> <city>" and "<city> <number>")
        for city_re, code in city_patterns:
            for line in post.splitlines():
                line_clean = line.strip()
                if not line_clean:
                    continue
                m_before = re.search(
                    rf"\b(1\d{{2}}[,.\s]?\d{{3}})\s*[:=\-]?\s*{city_re}\b",
                    line_clean,
                    flags=re.IGNORECASE,
                )
                m_after = re.search(
                    rf"\b{city_re}\b[^0-9\n]{{0,15}}\b(1\d{{2}}[,.\s]?\d{{3}})\b",
                    line_clean,
                    flags=re.IGNORECASE,
                )
                m = m_before or m_after
                if m:
                    val = _clean_num(m.group(1))
                    norm = _normalize_usd_100(val) if val else None
                    if norm:
                        extracted[code] = norm

        # 2. Check Gold Ounce in post (e.g., "یەک ئۆنسی زێڕ=3567$")
        m_oz = re.search(
            r"(?:ئۆنس(?:ی|ەی)?\s*زێڕ|أونصة\s*الذهب|اونصة)\s*[:=\-]?\s*\$?\s*([\d,]{4,7}(?:\.\d+)?)\s*\$?",
            post,
        )
        if m_oz:
            oz_val = _clean_num(m_oz.group(1))
            if oz_val and 1500.0 <= oz_val <= 15000.0:
                extracted["XAU_OZ"] = round(oz_val, 2)

        # 3. Check Kurdistan Gold Syndicate Mithqal prices (18, 21, 22, 24)
        # e.g., "مسقاڵێک زێڕ عەیار 21=900,000" or "مثقال ذهب عيار 21 = 900,000"
        for karat_num, g_code in (
            ("24", "GOLD_24K"),
            ("22", "GOLD_22K"),
            ("21", "GOLD_21K"),
            ("18", "GOLD_18K"),
        ):
            m_g = re.search(
                rf"(?:عەیار(?:ە)?|عيار|عیار)\s*{karat_num}\s*[:=\-]\s*([\d,.]{{6,9}})",
                post,
            )
            if m_g:
                g_val = _clean_num(m_g.group(1))
                if g_val and 300000.0 <= g_val <= 3000000.0:
                    extracted[g_code] = float(int(round(g_val)))

        # 4. Check Toman if explicitly posted (e.g. "تمەن: 2,350" or "100 هەزار تمەن = 2350")
        m_toman = re.search(
            r"(?:١٠٠\s*هەزار\s*تمەن|100\s*هەزار\s*تمەن|تمەن(?:ی\s*ئێرانی)?)\s*[:=\-]\s*([\d,]{3,6})",
            post,
        )
        if m_toman:
            t_val = _clean_num(m_toman.group(1))
            if t_val and 1000.0 <= t_val <= 15000.0:
                extracted["TOMAN_100K"] = round(t_val)

    # If Kurdistan syndicate post had 21K (and 22K/18K) but omitted 24K, derive 24K proportionally
    if "GOLD_21K" in extracted and "GOLD_24K" not in extracted:
        raw_24 = extracted["GOLD_21K"] * (24.0 / 21.0)
        extracted["GOLD_24K"] = float(int(round(raw_24 / 500.0)) * 500)

    # Set USD_100 from Erbil (or Suli) if available
    if "USD_ERBIL" in extracted:
        extracted["USD_100"] = extracted["USD_ERBIL"]
    elif "USD_SULI" in extracted:
        extracted["USD_100"] = extracted["USD_SULI"]

    return extracted


def calculate_all_currency_cross_rates(
    usd_100_iqd: float,
    usd_fx_rates: dict[str, float],
) -> dict[str, float]:
    """
    Calculate Kurdistan/Iraq parallel market prices in IQD for all 16 tracked currencies
    by multiplying international USD cross-rates by the live parallel market USD_100 rate.

    usd_fx_rates: mapping of {ISO_CODE: units_per_1_USD} (e.g. {'EUR': 0.92, 'TRY': 34.5}).
    """
    if usd_100_iqd <= 0:
        raise ValueError("usd_100_iqd must be positive.")

    results: dict[str, float] = {"USD_100": float(round(usd_100_iqd))}
    one_usd_iqd = usd_100_iqd / 100.0

    for code in CURRENCY_CODES:
        if code == "USD_100":
            continue
        meta = ASSETS[code]
        iso = meta.fx_iso
        if not iso:
            continue

        raw_rate = usd_fx_rates.get(iso)

        if code == "TOMAN_100K":
            # 1 Toman = 10 IRR -> 100,000 Toman = 1,000,000 IRR.
            # Note: open.er-api.com often reports official CBI IRR (~42,000 IRR/USD)
            # instead of free-market IRR (~650,000 IRR/USD = 65,000 Toman/USD).
            if raw_rate and raw_rate >= 250000.0:
                toman_per_usd = raw_rate / 10.0
            else:
                toman_per_usd = 66500.0  # Free market Toman per 1 USD fallback
            iqd_for_100k_toman = (100000.0 / toman_per_usd) * one_usd_iqd
            results[code] = float(int(round(iqd_for_100k_toman / 50.0)) * 50)
            continue

        if code == "SYP_1M":
            # 1,000,000 SYP in IQD
            if raw_rate and raw_rate >= 10000.0:
                syp_per_usd = raw_rate
            else:
                syp_per_usd = 14700.0
            iqd_for_1m_syp = (1000000.0 / syp_per_usd) * one_usd_iqd
            results[code] = float(int(round(iqd_for_1m_syp / 250.0)) * 250)
            continue

        if not raw_rate or raw_rate <= 0:
            continue

        # Standard 100-unit currency: 100 units of ISO = (100 / raw_rate) USD
        iqd_for_base = (meta.base_amount / raw_rate) * one_usd_iqd
        step = 250.0 if iqd_for_base >= 25000.0 else 50.0
        results[code] = float(int(round(iqd_for_base / step)) * int(step))

    return results


class IraqMarketPriceProvider(PriceProvider):
    """
    Production live price provider for Kurdistan & Iraq parallel market rates:
      1. Optional LOCAL_FX_API_URL / LOCAL_FX_API_KEY
      2. https://iraqsm.com/en/fx and https://iraqsm.com/en/gold
      3. https://t.me/s/BorsayKurdistan (Erbil/Suli 100$ & Gold Syndicate prices)
      4. https://open.er-api.com/v6/latest/USD cross-rates for all 16 currencies
    """

    def __init__(
        self,
        gold_api_key: str = "",
        local_fx_api_url: str = "",
        local_fx_api_key: str = "",
        timeout_seconds: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.gold_api_key = gold_api_key.strip()
        self.local_fx_api_url = local_fx_api_url.strip()
        self.local_fx_api_key = local_fx_api_key.strip()
        self.timeout_seconds = timeout_seconds
        self._client = client

    async def _fetch_text(
        self, client: httpx.AsyncClient, url: str
    ) -> str | None:
        try:
            resp = await client.get(
                url, headers=DEFAULT_BROWSER_HEADERS, follow_redirects=True
            )
            if resp.status_code == 200 and resp.text:
                return resp.text
        except Exception as exc:
            logger.debug("Failed to fetch %s: %s", url, exc)
        return None

    async def _fetch_custom_local_api(
        self, client: httpx.AsyncClient
    ) -> dict[str, float]:
        if not self.local_fx_api_url:
            return {}
        headers = dict(DEFAULT_BROWSER_HEADERS)
        if self.local_fx_api_key:
            headers["Authorization"] = f"Bearer {self.local_fx_api_key}"
            headers["x-api-key"] = self.local_fx_api_key
        try:
            resp = await client.get(
                self.local_fx_api_url, headers=headers, follow_redirects=True
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict):
                    prices_node = data.get("prices", data)
                    if isinstance(prices_node, dict):
                        return {
                            k.upper(): float(v)
                            for k, v in prices_node.items()
                            if k.upper() in ASSETS and float(v) > 0
                        }
        except Exception as exc:
            logger.debug("Custom LOCAL_FX_API_URL fetch failed: %s", exc)
        return {}

    async def _fetch_global_fx_rates(
        self, client: httpx.AsyncClient
    ) -> dict[str, float]:
        try:
            resp = await client.get(
                "https://open.er-api.com/v6/latest/USD", timeout=8.0
            )
            if resp.status_code == 200:
                data = resp.json()
                rates = data.get("rates", {})
                if isinstance(rates, dict):
                    return {
                        k.upper(): float(v)
                        for k, v in rates.items()
                        if isinstance(v, (int, float)) and float(v) > 0
                    }
        except Exception as exc:
            logger.debug("Global FX endpoint failed: %s", exc)
        return {}

    async def _fetch_silver_oz(
        self, client: httpx.AsyncClient
    ) -> float | None:
        """Fetch live global Silver spot/futures price (XAG_OZ in USD) from Yahoo Finance SI=F."""
        try:
            resp = await client.get(
                "https://query1.finance.yahoo.com/v8/finance/chart/SI=F?range=5d&interval=1d",
                headers=DEFAULT_BROWSER_HEADERS,
                timeout=8.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                res = data.get("chart", {}).get("result", [])
                if res:
                    meta_price = res[0].get("meta", {}).get("regularMarketPrice")
                    if meta_price and float(meta_price) > 5.0:
                        return round(float(meta_price), 2)
                    closes = (
                        res[0]
                        .get("indicators", {})
                        .get("quote", [{}])[0]
                        .get("close", [])
                    )
                    valid_closes = [float(c) for c in closes if c is not None and float(c) > 5.0]
                    if valid_closes:
                        return round(valid_closes[-1], 2)
        except Exception as exc:
            logger.debug("Yahoo SI=F silver fetch failed: %s", exc)

        try:
            resp = await client.get("https://api.gold-api.com/price/XAG", timeout=6.0)
            if resp.status_code == 200:
                price = float(resp.json().get("price", 0))
                if price > 5.0:
                    return round(price, 2)
        except Exception as exc:
            logger.debug("Fallback silver API failed: %s", exc)

        return None

    async def fetch_prices(
        self, current_prices: dict[str, float]
    ) -> dict[str, float]:
        # Start with current DB prices (or seed values if missing)
        result: dict[str, float] = {}
        for code, meta in ASSETS.items():
            cur = current_prices.get(code)
            result[code] = float(cur) if (cur and cur > 0) else meta.seed_price

        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self.timeout_seconds)

        try:
            fx_html = await self._fetch_text(client, "https://iraqsm.com/en/fx")
            gold_html = await self._fetch_text(
                client, "https://iraqsm.com/en/gold"
            )
            tg_html = await self._fetch_text(
                client, "https://t.me/s/BorsayKurdistan"
            )
            global_fx = await self._fetch_global_fx_rates(client)
            silver_oz = await self._fetch_silver_oz(client)
            custom_api = await self._fetch_custom_local_api(client)
        finally:
            if owns_client:
                await client.aclose()

        iraqsm_fx = parse_iraqsm_fx_html(fx_html or "")
        iraqsm_gold = parse_iraqsm_gold_html(gold_html or "")
        tg_data = parse_borsay_kurdistan_html(tg_html or "")

        # 1. Merge IraqSM FX & Gold first (provides Baghdad Kifah, XAU_OZ, and Iraq Mithqal prices)
        result.update(iraqsm_fx)
        result.update(iraqsm_gold)

        # 2. Merge BorsayKurdistan Telegram data for Erbil & Sulaymaniyah live USD rates
        # Note: For gold Mithqal prices, if IraqSM has live today's spot-derived Mithqal prices
        # and XAU_OZ, we prefer live spot-synchronized Mithqal prices unless IraqSM gold was unavailable.
        for k, v in tg_data.items():
            if k in ("GOLD_18K", "GOLD_21K", "GOLD_22K", "GOLD_24K", "XAU_OZ"):
                if k not in iraqsm_gold:
                    result[k] = v
            else:
                result[k] = v

        # 3. Merge optional custom local API last (highest priority external source)
        result.update(custom_api)

        # 4. Determine canonical parallel-market USD_100 and fill any missing city markets
        live_usd_100 = (
            tg_data.get("USD_ERBIL")
            or iraqsm_fx.get("USD_ERBIL")
            or tg_data.get("USD_SULI")
            or iraqsm_fx.get("USD_BAGHDAD")
            or result["USD_100"]
        )
        result["USD_100"] = live_usd_100

        if "USD_ERBIL" not in tg_data and "USD_ERBIL" not in iraqsm_fx:
            result["USD_ERBIL"] = live_usd_100
        if "USD_SULI" not in tg_data and "USD_SULI" not in iraqsm_fx:
            result["USD_SULI"] = result["USD_ERBIL"] + 100.0
        if "USD_DUHOK" not in tg_data and "USD_DUHOK" not in iraqsm_fx:
            result["USD_DUHOK"] = result["USD_ERBIL"]
        if "USD_BAGHDAD" not in iraqsm_fx and "USD_BAGHDAD" not in tg_data:
            result["USD_BAGHDAD"] = live_usd_100
        if "USD_BASRA" not in iraqsm_fx and "USD_BASRA" not in tg_data:
            result["USD_BASRA"] = result["USD_BAGHDAD"]

        # 5. Compute all 16 currency cross-rates in IQD using live parallel market USD_100
        if global_fx:
            cross_rates = calculate_all_currency_cross_rates(
                usd_100_iqd=result["USD_100"],
                usd_fx_rates=global_fx,
            )
            # Keep directly scraped Kurdistan market Toman if BorsayKurdistan posted it
            scraped_toman = tg_data.get("TOMAN_100K")
            result.update(cross_rates)
            if scraped_toman:
                result["TOMAN_100K"] = scraped_toman

        # 6. Ensure local Gold Mithqal prices (18K, 21K, 22K, 24K) reflect live USD_100 & XAU_OZ
        # If neither IraqSM Gold nor Telegram Gold provided Mithqal prices, calculate from XAU_OZ * USD_100
        if not any(k in iraqsm_gold for k in ("GOLD_18K", "GOLD_21K", "GOLD_22K", "GOLD_24K")):
            if not any(k in tg_data for k in ("GOLD_18K", "GOLD_21K", "GOLD_22K", "GOLD_24K")):
                mithqals = calculate_mithqal_prices(
                    xau_oz=result["XAU_OZ"],
                    usd_100=result["USD_100"],
                )
                result.update(mithqals)
        elif "USD_ERBIL" in tg_data and "XAU_OZ" in iraqsm_gold:
            # Recalculate Mithqal using live world ounce + live Kurdistan Erbil USD_100 rate
            mithqals = calculate_mithqal_prices(
                xau_oz=result["XAU_OZ"],
                usd_100=result["USD_100"],
            )
            result.update(mithqals)

        # 7. Update Silver Ounce (XAG_OZ) and local Kurdistan Silver Gram & Mithqal in IQD
        if silver_oz is not None and silver_oz > 0 and "XAG_OZ" not in custom_api:
            result["XAG_OZ"] = silver_oz

        silver_iqd = calculate_silver_prices(
            xag_oz=result["XAG_OZ"],
            usd_100=result["USD_100"],
        )
        for s_code, s_val in silver_iqd.items():
            if s_code not in custom_api:
                result[s_code] = s_val

        return result
