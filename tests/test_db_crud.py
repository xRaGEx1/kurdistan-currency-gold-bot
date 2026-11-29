"""Unit tests for async SQLite CRUD operations (users, prices, price_history, alerts)."""

from __future__ import annotations

from pathlib import Path

import pytest

from bot.config import ASSETS, CITY_CODES, CURRENCY_CODES, GOLD_CODES
from bot.db.repository import DatabaseRepository


class TestDatabaseRepositoryCRUD:
    async def test_init_db_seeds_all_tracked_assets(
        self, tmp_path: Path
    ) -> None:
        repo = DatabaseRepository(str(tmp_path / "crud.db"))
        await repo.init_db()

        all_prices = await repo.get_all_prices()
        assert set(all_prices.keys()) == set(ASSETS.keys())

        cities = await repo.get_all_prices(category="city")
        assert set(cities.keys()) == set(CITY_CODES)

        currencies = await repo.get_all_prices(category="currency")
        assert set(currencies.keys()) == set(CURRENCY_CODES)
        assert len(currencies) == 16

        golds = await repo.get_all_prices(category="gold")
        assert set(golds.keys()) == set(GOLD_CODES)

    async def test_users_crud_and_active_status(self, tmp_path: Path) -> None:
        repo = DatabaseRepository(str(tmp_path / "users.db"))
        await repo.init_db()

        u1 = await repo.upsert_user(101, "aram", "Aram")
        assert u1.user_id == 101
        assert u1.username == "aram"
        assert u1.is_active is True

        # Update username
        u1_updated = await repo.upsert_user(101, "aram_krd", "Aram K.")
        assert u1_updated.username == "aram_krd"
        assert u1_updated.first_name == "Aram K."

        await repo.upsert_user(102, "shilan", "Shilan")
        assert await repo.get_all_active_user_ids() == [101, 102]

        # Deactivate user 101
        await repo.set_user_active(101, False)
        assert await repo.get_all_active_user_ids() == [102]

    async def test_prices_update_and_history_tracking(
        self, tmp_path: Path
    ) -> None:
        repo = DatabaseRepository(str(tmp_path / "prices.db"))
        await repo.init_db({"USD_100": 150000.0})

        initial = await repo.get_price("USD_100")
        assert initial is not None
        assert initial.price == pytest.approx(150000.0)
        assert initial.previous_price == pytest.approx(150000.0)
        assert initial.source == "seed"

        # First live API hydration from 'seed' -> previous_price resets to new live price
        # so no fake delta arrow is displayed against static seed values
        hydrated = await repo.update_price("USD_100", 167000.0, source="api")
        assert hydrated.price == pytest.approx(167000.0)
        assert hydrated.previous_price == pytest.approx(167000.0)
        assert hydrated.source == "api"

        # Subsequent live update to 168,000 -> previous_price tracks 167,000
        upd1 = await repo.update_price("USD_100", 168000.0, source="admin")
        assert upd1.price == pytest.approx(168000.0)
        assert upd1.previous_price == pytest.approx(167000.0)
        assert upd1.source == "admin"

        # No-op API update with same price 168,000 -> previous_price stays 167,000
        upd2 = await repo.update_price("USD_100", 168000.0, source="api")
        assert upd2.price == pytest.approx(168000.0)
        assert upd2.previous_price == pytest.approx(167000.0)

        history = await repo.get_price_history("USD_100")
        assert len(history) >= 3
        assert history[0][0] == pytest.approx(168000.0)

    async def test_alerts_crud_and_stats(self, tmp_path: Path) -> None:
        repo = DatabaseRepository(str(tmp_path / "alerts_crud.db"))
        await repo.init_db()

        await repo.upsert_user(501, "user501", "Dara")
        a1 = await repo.create_alert(501, "USD_100", ">=", 152000.0, 150500.0)
        a2 = await repo.create_alert(501, "GOLD_21K", "<=", 550000.0, 561000.0)

        active = await repo.get_user_active_alerts(501)
        assert len(active) == 2

        await repo.mark_alert_triggered(a1.id)
        stats = await repo.get_stats()
        assert stats.total_users == 1
        assert stats.active_users == 1
        assert stats.active_alerts == 1
        assert stats.triggered_alerts == 1
        assert stats.last_price_update is not None

        deleted = await repo.delete_alert(a2.id, user_id=501)
        assert deleted is True
        assert await repo.get_user_active_alerts(501) == []
