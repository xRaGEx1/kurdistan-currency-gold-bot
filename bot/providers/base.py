"""Abstract PriceProvider interface for pluggable currency and gold price sources."""

from __future__ import annotations

from abc import ABC, abstractmethod


class PriceProvider(ABC):
    """Abstract interface for fetching currency and gold market prices."""

    @abstractmethod
    async def fetch_prices(
        self, current_prices: dict[str, float]
    ) -> dict[str, float]:
        """Fetch latest prices and return a dictionary of {asset_code: price}."""
        raise NotImplementedError
