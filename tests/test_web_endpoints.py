"""
Unit tests for the FastAPI production webhook & cron entrypoint (`web.py`):
  - GET /health
  - GET /cron (valid & invalid key)
  - POST /webhook/{secret} (valid & invalid secret)
  - Lifespan startup webhook auto-registration when RENDER_EXTERNAL_URL / WEBHOOK_BASE_URL is set.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from bot.config import Settings
from bot.db.repository import DatabaseRepository
from bot.providers.base import PriceProvider
from web import create_web_app


class DummyPriceProvider(PriceProvider):
    """Deterministic price provider for testing /cron refresh cycles."""

    async def fetch_prices(
        self, current_prices: dict[str, float]
    ) -> dict[str, float]:
        updated = dict(current_prices)
        updated["USD_100"] = 170000.0
        updated["GOLD_21K"] = 905000.0
        return updated


def _build_mock_ptb_app(repo: DatabaseRepository) -> MagicMock:
    """Create a lightweight mock PTB Application backed by a real SQLite repository."""
    mock_app = MagicMock()
    mock_bot = MagicMock()
    mock_bot.defaults = None
    mock_bot.send_message = AsyncMock()
    mock_bot.set_webhook = AsyncMock()
    mock_app.bot = mock_bot
    mock_app.process_update = AsyncMock()
    mock_app.bot_data = {
        "repo": repo,
        "provider": DummyPriceProvider(),
    }
    return mock_app


class TestWebEndpoints:
    async def test_health_endpoint(self, tmp_path: Path) -> None:
        repo = DatabaseRepository(str(tmp_path / "web_health.db"))
        await repo.init_db()
        mock_ptb = _build_mock_ptb_app(repo)
        cfg = Settings(
            bot_token="123:ABC",
            webhook_secret="wh_sec_123",
            cron_secret="cron_sec_456",
            database_path=str(tmp_path / "web_health.db"),
        )
        app = create_web_app(
            ptb_app=mock_ptb,
            settings=cfg,
            register_webhook_on_startup=False,
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            resp = await client.get("/health")

        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    async def test_cron_endpoint_valid_and_invalid_key(
        self, tmp_path: Path
    ) -> None:
        repo = DatabaseRepository(str(tmp_path / "web_cron.db"))
        await repo.init_db({"USD_100": 168000.0})

        # Create an active alert that should trigger when DummyPriceProvider updates USD_100 to 170,000
        await repo.create_alert(
            user_id=777111,
            asset_code="USD_100",
            condition=">=",
            target_price=169500.0,
            created_price=168000.0,
        )

        mock_ptb = _build_mock_ptb_app(repo)
        cfg = Settings(
            bot_token="123:ABC",
            webhook_secret="wh_sec_123",
            cron_secret="my_valid_cron_key",
            database_path=str(tmp_path / "web_cron.db"),
        )
        app = create_web_app(
            ptb_app=mock_ptb,
            settings=cfg,
            register_webhook_on_startup=False,
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            # 1. Missing key -> 403
            r_missing = await client.get("/cron")
            assert r_missing.status_code == 403

            # 2. Invalid key -> 403
            r_wrong = await client.get("/cron?key=wrong_key")
            assert r_wrong.status_code == 403

            # 3. Valid key -> 200, updates prices and triggers the alert
            r_ok = await client.get("/cron?key=my_valid_cron_key")
            assert r_ok.status_code == 200
            data = r_ok.json()
            assert data["status"] == "ok"
            assert data["updated_assets_count"] > 0
            assert data["triggered_alerts_count"] == 1
            mock_ptb.bot.send_message.assert_awaited_once()

    async def test_webhook_endpoint_valid_and_invalid_secret(
        self, tmp_path: Path
    ) -> None:
        repo = DatabaseRepository(str(tmp_path / "web_wh.db"))
        await repo.init_db()
        mock_ptb = _build_mock_ptb_app(repo)
        cfg = Settings(
            bot_token="123:ABC",
            webhook_secret="super_secret_wh_token",
            cron_secret="cron_sec",
            database_path=str(tmp_path / "web_wh.db"),
        )
        app = create_web_app(
            ptb_app=mock_ptb,
            settings=cfg,
            register_webhook_on_startup=False,
        )

        sample_update_json = {
            "update_id": 987654321,
            "message": {
                "message_id": 42,
                "date": 1700000000,
                "chat": {"id": 1106689868, "type": "private"},
                "from": {
                    "id": 1106689868,
                    "is_bot": False,
                    "first_name": "Soran",
                },
                "text": "٣٠٠ دۆلار",
            },
        }

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            # 1. Invalid webhook secret -> 403
            r_bad = await client.post(
                "/webhook/wrong_secret", json=sample_update_json
            )
            assert r_bad.status_code == 403
            mock_ptb.process_update.assert_not_awaited()

            # 2. Valid webhook secret -> 200 & feeds Update to ptb_app.process_update
            r_good = await client.post(
                "/webhook/super_secret_wh_token", json=sample_update_json
            )
            assert r_good.status_code == 200
            assert r_good.json() == {"ok": True}
            mock_ptb.process_update.assert_awaited_once()
            processed_update = mock_ptb.process_update.call_args[0][0]
            assert processed_update.update_id == 987654321

    async def test_lifespan_registers_webhook_when_base_url_configured(
        self, tmp_path: Path
    ) -> None:
        repo = DatabaseRepository(str(tmp_path / "web_lifespan.db"))
        mock_ptb = _build_mock_ptb_app(repo)
        cfg = Settings(
            bot_token="123:ABC",
            webhook_secret="my_wh_sec",
            cron_secret="my_cron_sec",
            webhook_base_url="https://kurdistan-bot.onrender.com",
            database_path=str(tmp_path / "web_lifespan.db"),
        )
        app = create_web_app(
            ptb_app=mock_ptb,
            settings=cfg,
            register_webhook_on_startup=True,
        )

        async with app.router.lifespan_context(app):
            mock_ptb.bot.set_webhook.assert_awaited_once_with(
                url="https://kurdistan-bot.onrender.com/webhook/my_wh_sec",
                drop_pending_updates=True,
            )

    def test_vercel_env_sets_tmp_database_path(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from bot.config import load_settings

        monkeypatch.setenv("VERCEL", "1")
        monkeypatch.setenv("VERCEL_URL", "kurdistan-bot.vercel.app")
        monkeypatch.delenv("WEBHOOK_BASE_URL", raising=False)
        monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)

        cfg = load_settings()
        assert cfg.database_path == "/tmp/bot.db"
        assert cfg.webhook_base_url == "https://kurdistan-bot.vercel.app"
