"""Unit tests for custom price alert triggering logic (>=, <=, no duplicate firing)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from bot.db.repository import DatabaseRepository, MaxAlertsExceededError
from bot.services.alerts_service import (
    check_and_trigger_alerts,
    should_trigger_alert,
)


class TestAlertConditionEvaluation:
    def test_should_trigger_alert_gte(self) -> None:
        assert should_trigger_alert(">=", 151000.0, 151000.0) is True
        assert should_trigger_alert(">=", 152000.0, 151000.0) is True
        assert should_trigger_alert(">=", 150999.0, 151000.0) is False

    def test_should_trigger_alert_lte(self) -> None:
        assert should_trigger_alert("<=", 149000.0, 149000.0) is True
        assert should_trigger_alert("<=", 148500.0, 149000.0) is True
        assert should_trigger_alert("<=", 149500.0, 149000.0) is False


class TestAlertTriggeringWorkflow:
    async def test_alert_triggers_once_and_does_not_spam(
        self, tmp_path: Path
    ) -> None:
        db_file = str(tmp_path / "test_alerts.db")
        repo = DatabaseRepository(db_file)
        await repo.init_db({"USD_100": 150000.0, "GOLD_21K": 560000.0})

        user_id = 111222333
        await repo.upsert_user(user_id, "soran_user", "Soran")

        # Create 3 alerts:
        # 1) USD_100 >= 151000 (should trigger when USD_100 rises to 151500)
        # 2) GOLD_21K <= 550000 (should trigger when GOLD_21K drops to 548000)
        # 3) USD_100 >= 155000 (should NOT trigger yet)
        a1 = await repo.create_alert(
            user_id, "USD_100", ">=", 151000.0, 150000.0
        )
        a2 = await repo.create_alert(
            user_id, "GOLD_21K", "<=", 550000.0, 560000.0
        )
        a3 = await repo.create_alert(
            user_id, "USD_100", ">=", 155000.0, 150000.0
        )

        mock_bot = AsyncMock()

        # Pass 1: initial prices -> no alerts should fire
        triggered_initial = await check_and_trigger_alerts(repo, bot=mock_bot)
        assert triggered_initial == []
        mock_bot.send_message.assert_not_called()

        # Pass 2: update USD_100 to 151500 and GOLD_21K to 548000
        await repo.update_prices_bulk(
            {"USD_100": 151500.0, "GOLD_21K": 548000.0}, source="admin"
        )
        triggered_pass2 = await check_and_trigger_alerts(repo, bot=mock_bot)
        triggered_ids = {t.alert.id for t in triggered_pass2}
        assert triggered_ids == {a1.id, a2.id}
        assert mock_bot.send_message.await_count == 2

        # Verify only a3 remains active
        remaining = await repo.get_user_active_alerts(user_id)
        assert [r.id for r in remaining] == [a3.id]

        # Pass 3: run check_and_trigger_alerts again at the same prices -> MUST NOT fire again!
        mock_bot.send_message.reset_mock()
        triggered_pass3 = await check_and_trigger_alerts(repo, bot=mock_bot)
        assert triggered_pass3 == []
        mock_bot.send_message.assert_not_called()

        # Reactivate a1 and verify it can fire again
        await repo.reactivate_alert(a1.id, user_id, current_price=151500.0)
        triggered_pass4 = await check_and_trigger_alerts(repo, bot=mock_bot)
        assert [t.alert.id for t in triggered_pass4] == [a1.id]

    async def test_max_alerts_per_user_enforced(self, tmp_path: Path) -> None:
        db_file = str(tmp_path / "test_limit.db")
        repo = DatabaseRepository(db_file)
        await repo.init_db()

        uid = 999888777
        max_limit = 3
        for i in range(max_limit):
            await repo.create_alert(
                uid,
                "USD_100",
                ">=",
                151000.0 + i * 500,
                150500.0,
                max_alerts=max_limit,
            )

        with pytest.raises(MaxAlertsExceededError) as exc_info:
            await repo.create_alert(
                uid,
                "USD_100",
                ">=",
                160000.0,
                150500.0,
                max_alerts=max_limit,
            )
        assert exc_info.value.limit == max_limit
