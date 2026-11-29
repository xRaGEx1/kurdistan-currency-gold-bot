"""
Live Macro & Global Financial News Ingestion Service (`bot/services/news_macro_service.py`).

Fetches and caches (30-minute TTL):
  1. 1-Year Daily OHLCV candles from Yahoo Finance for Gold (`GC=F`) and Silver (`SI=F`).
  2. 3-Month Daily OHLCV candles for US Dollar Index (`DX-Y.NYB`), US 10Y Treasury Yield (`^TNX`), and Crude Oil (`CL=F`).
  3. Real, verifiable financial/geopolitical headlines from Google News RSS feeds using
     Python's standard `xml.etree.ElementTree` (with strict deduplication and zero fabrication).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
import re
import time
import xml.etree.ElementTree as ET
import httpx

from bot.services.gold_forecast import OhlcvCandle, parse_yahoo_chart_json

logger = logging.getLogger(__name__)

# Yahoo Finance public chart API endpoints
YAHOO_GC_1Y_URL = "https://query1.finance.yahoo.com/v8/finance/chart/GC=F?range=1y&interval=1d"
YAHOO_SI_1Y_URL = "https://query1.finance.yahoo.com/v8/finance/chart/SI=F?range=1y&interval=1d"
YAHOO_DXY_3M_URL = "https://query1.finance.yahoo.com/v8/finance/chart/DX-Y.NYB?range=3mo&interval=1d"
YAHOO_TNX_3M_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%5ETNX?range=3mo&interval=1d"
YAHOO_OIL_3M_URL = "https://query1.finance.yahoo.com/v8/finance/chart/CL=F?range=3mo&interval=1d"

# Public Google News RSS feeds for Gold, Silver, Fed, Inflation, and Geopolitics
GOOGLE_NEWS_RSS_URLS: tuple[str, ...] = (
    "https://news.google.com/rss/search?q=(gold+price+OR+silver+price+OR+Federal+Reserve+OR+US+inflation+OR+geopolitical+tensions)+when:3d&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=(XAUUSD+OR+central+bank+gold+OR+interest+rates+OR+middle+east+economy)+when:5d&hl=en-US&gl=US&ceid=US:en",
)

DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,application/rss+xml,application/xml,text/xml,*/*;q=0.8",
}


@dataclass(frozen=True)
class NewsHeadline:
    """Single real, verifiable news headline parsed from RSS."""

    title: str
    source: str
    pub_date: str
    link: str
    timestamp: float = 0.0


@dataclass(frozen=True)
class MacroSeriesSnapshot:
    """Current value and 14-day percent change of a macro indicator (DXY, TNX, Oil)."""

    symbol: str
    current: float
    change_14d_pct: float
    trend: str  # 'rising' | 'falling' | 'flat'


@dataclass
class MacroNewsBundle:
    """Bundled 1-year gold/silver candles, macro indicators, and top 10 deduplicated RSS headlines."""

    gold_candles: list[OhlcvCandle] = field(default_factory=list)
    silver_candles: list[OhlcvCandle] = field(default_factory=list)
    dxy: MacroSeriesSnapshot | None = None
    us10y: MacroSeriesSnapshot | None = None
    oil: MacroSeriesSnapshot | None = None
    headlines: list[NewsHeadline] = field(default_factory=list)
    fetched_at: float = 0.0


def _parse_pub_date(raw_date: str) -> tuple[str, float]:
    """Parse RFC-2822 RSS pubDate into clean YYYY-MM-DD HH:MM UTC string and epoch float."""
    if not raw_date:
        return "", 0.0
    try:
        dt = parsedate_to_datetime(raw_date.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        utc_dt = dt.astimezone(timezone.utc)
        return utc_dt.strftime("%Y-%m-%d %H:%M UTC"), utc_dt.timestamp()
    except Exception:
        return raw_date.strip()[:25], 0.0


def parse_rss_xml(xml_text: str) -> list[NewsHeadline]:
    """
    Parse an RSS 2.0 XML document using xml.etree.ElementTree and extract
    verifiable headlines with their exact source, publish date, and link.
    """
    if not xml_text or not xml_text.strip():
        return []

    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError as exc:
        logger.debug("RSS XML parse error: %s", exc)
        return []

    items: list[NewsHeadline] = []
    for item_el in root.findall(".//item"):
        raw_title = (item_el.findtext("title") or "").strip()
        if not raw_title:
            continue

        link = (item_el.findtext("link") or "").strip()
        raw_pub = (item_el.findtext("pubDate") or "").strip()
        source_el = item_el.find("source")
        source_name = (
            source_el.text.strip()
            if (source_el is not None and source_el.text)
            else ""
        )

        # Google News RSS often appends " - Source Name" to the <title>
        clean_title = raw_title
        if " - " in raw_title:
            head, tail = raw_title.rsplit(" - ", 1)
            if not source_name:
                source_name = tail.strip()
            if source_name and tail.strip().lower() == source_name.lower():
                clean_title = head.strip()

        if not source_name:
            source_name = "Financial News"

        pub_str, ts = _parse_pub_date(raw_pub)
        items.append(
            NewsHeadline(
                title=clean_title,
                source=source_name,
                pub_date=pub_str,
                link=link,
                timestamp=ts,
            )
        )

    return items


def deduplicate_and_rank_headlines(
    items: list[NewsHeadline], limit: int = 10
) -> list[NewsHeadline]:
    """
    Deduplicate headlines by normalized title and return the top `limit` freshest headlines.
    """
    seen_keys: set[str] = set()
    unique: list[NewsHeadline] = []

    # Sort newest first by timestamp (preserving original order for equal timestamps)
    sorted_items = sorted(items, key=lambda h: h.timestamp, reverse=True)

    for item in sorted_items:
        norm_key = re.sub(r"[^a-z0-9]+", "", item.title.lower())
        if not norm_key or len(norm_key) < 10:
            continue
        # Check prefix similarity to avoid near-duplicate syndicated titles
        short_key = norm_key[:55]
        if short_key in seen_keys:
            continue
        seen_keys.add(short_key)
        unique.append(item)
        if len(unique) >= limit:
            break

    return unique


def summarize_macro_candles(
    symbol: str, candles: list[OhlcvCandle]
) -> MacroSeriesSnapshot | None:
    """Compute current level and 14-trading-day percent change from daily candles."""
    if not candles:
        return None
    current = candles[-1].close
    ref_idx = max(0, len(candles) - 15)
    ref_close = candles[ref_idx].close
    if ref_close <= 0:
        return MacroSeriesSnapshot(
            symbol=symbol, current=round(current, 2), change_14d_pct=0.0, trend="flat"
        )

    pct = ((current - ref_close) / ref_close) * 100.0
    if pct > 0.35:
        trend = "rising"
    elif pct < -0.35:
        trend = "falling"
    else:
        trend = "flat"

    return MacroSeriesSnapshot(
        symbol=symbol,
        current=round(current, 2),
        change_14d_pct=round(pct, 2),
        trend=trend,
    )


class NewsMacroService:
    """
    Async service with 30-minute TTL caching for 1-year Gold/Silver candles,
    macro indicators (DXY, US 10Y Yield, Crude Oil), and top 10 Google News RSS headlines.
    """

    def __init__(
        self,
        cache_ttl_seconds: int = 1800,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.cache_ttl_seconds = cache_ttl_seconds
        self._client = client
        self._cached_bundle: MacroNewsBundle | None = None

    async def _fetch_yahoo_candles(
        self, client: httpx.AsyncClient, url: str, max_candles: int = 260
    ) -> list[OhlcvCandle]:
        try:
            resp = await client.get(
                url, headers=DEFAULT_HEADERS, follow_redirects=True
            )
            if resp.status_code == 200:
                payload = resp.json()
                return self._parse_full_yahoo_chart(payload, max_candles=max_candles)
        except Exception as exc:
            logger.debug("Yahoo chart fetch failed for %s: %s", url, exc)
        return []

    @staticmethod
    def _parse_full_yahoo_chart(
        payload: dict, max_candles: int = 260
    ) -> list[OhlcvCandle]:
        """Parse up to 1 year (~252 trading days) of daily candles from Yahoo Finance JSON."""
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
                open_f = (
                    float(opens[idx])
                    if (idx < len(opens) and opens[idx] is not None)
                    else close_f
                )
                high_f = (
                    float(highs[idx])
                    if (idx < len(highs) and highs[idx] is not None)
                    else max(open_f, close_f)
                )
                low_f = (
                    float(lows[idx])
                    if (idx < len(lows) and lows[idx] is not None)
                    else min(open_f, close_f)
                )
                vol_f = (
                    float(volumes[idx])
                    if (idx < len(volumes) and volumes[idx] is not None)
                    else 0.0
                )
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
            return candles[-max_candles:]
        except Exception:
            return parse_yahoo_chart_json(payload)

    async def _fetch_rss_headlines(
        self, client: httpx.AsyncClient
    ) -> list[NewsHeadline]:
        all_items: list[NewsHeadline] = []
        for url in GOOGLE_NEWS_RSS_URLS:
            try:
                resp = await client.get(
                    url, headers=DEFAULT_HEADERS, follow_redirects=True
                )
                if resp.status_code == 200 and resp.text:
                    all_items.extend(parse_rss_xml(resp.text))
            except Exception as exc:
                logger.debug("RSS fetch failed for %s: %s", url, exc)

        return deduplicate_and_rank_headlines(all_items, limit=10)

    async def get_macro_news_bundle(
        self, force_refresh: bool = False
    ) -> MacroNewsBundle:
        """Return cached or freshly fetched MacroNewsBundle (30-min default TTL)."""
        now = time.monotonic()
        if (
            not force_refresh
            and self._cached_bundle is not None
            and (now - self._cached_bundle.fetched_at) < self.cache_ttl_seconds
        ):
            return self._cached_bundle

        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=10.0)
        try:
            gold_candles = await self._fetch_yahoo_candles(
                client, YAHOO_GC_1Y_URL, max_candles=260
            )
            silver_candles = await self._fetch_yahoo_candles(
                client, YAHOO_SI_1Y_URL, max_candles=260
            )
            dxy_candles = await self._fetch_yahoo_candles(
                client, YAHOO_DXY_3M_URL, max_candles=70
            )
            tnx_candles = await self._fetch_yahoo_candles(
                client, YAHOO_TNX_3M_URL, max_candles=70
            )
            oil_candles = await self._fetch_yahoo_candles(
                client, YAHOO_OIL_3M_URL, max_candles=70
            )
            headlines = await self._fetch_rss_headlines(client)
        finally:
            if owns_client:
                await client.aclose()

        bundle = MacroNewsBundle(
            gold_candles=gold_candles,
            silver_candles=silver_candles,
            dxy=summarize_macro_candles("DXY", dxy_candles),
            us10y=summarize_macro_candles("US10Y", tnx_candles),
            oil=summarize_macro_candles("OIL", oil_candles),
            headlines=headlines,
            fetched_at=now,
        )
        self._cached_bundle = bundle
        return bundle
