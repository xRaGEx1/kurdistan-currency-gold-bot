"""Async SQLite data access layer using aiosqlite."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import aiosqlite

from bot.config import ASSETS
from bot.db.schema import SCHEMA_SQL
from bot.utils.text import now_baghdad_str


class MaxAlertsExceededError(Exception):
    """Raised when a user attempts to create more active alerts than allowed."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"Maximum active alerts limit ({limit}) reached.")


@dataclass(frozen=True)
class UserRecord:
    user_id: int
    username: str | None
    first_name: str | None
    is_active: bool
    created_at: str
    last_seen_at: str


@dataclass(frozen=True)
class PriceRecord:
    code: str
    category: str
    price: float
    previous_price: float
    unit_currency: str
    source: str
    updated_at: str


@dataclass(frozen=True)
class AlertRecord:
    id: int
    user_id: int
    asset_code: str
    condition: str  # '>=' | '<='
    target_price: float
    created_price: float
    is_active: bool
    is_triggered: bool
    created_at: str
    triggered_at: str | None


@dataclass(frozen=True)
class BotStats:
    total_users: int
    active_users: int
    active_alerts: int
    triggered_alerts: int
    last_price_update: str | None


class DatabaseRepository:
    """Async repository managing SQLite persistence for the bot."""

    def __init__(self, db_path: str = "data/bot.db") -> None:
        if os.getenv("VERCEL", "").strip() and db_path == "data/bot.db":
            self.db_path = "/tmp/bot.db"
        else:
            self.db_path = db_path

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[aiosqlite.Connection]:
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA foreign_keys = ON;")
            yield conn

    async def init_db(self, seed_prices: dict[str, float] | None = None) -> None:
        """Create tables, indexes, and seed default Kurdistan market prices if missing."""
        async with self._connect() as conn:
            await conn.executescript(SCHEMA_SQL)
            now = now_baghdad_str()

            for code, meta in ASSETS.items():
                initial_val = (
                    seed_prices.get(code, meta.seed_price)
                    if seed_prices
                    else meta.seed_price
                )
                cursor = await conn.execute(
                    "SELECT code FROM prices WHERE code = ?", (code,)
                )
                row = await cursor.fetchone()
                if row is None:
                    await conn.execute(
                        """
                        INSERT INTO prices (code, category, price, previous_price, unit_currency, source, updated_at)
                        VALUES (?, ?, ?, ?, ?, 'seed', ?)
                        """,
                        (
                            code,
                            meta.category,
                            float(initial_val),
                            float(initial_val),
                            meta.unit_currency,
                            now,
                        ),
                    )
                    await conn.execute(
                        """
                        INSERT INTO price_history (code, price, source, recorded_at)
                        VALUES (?, ?, 'seed', ?)
                        """,
                        (code, float(initial_val), now),
                    )
            await conn.commit()

    # -------------------------------------------------------------------------
    # Users CRUD
    # -------------------------------------------------------------------------
    async def upsert_user(
        self,
        user_id: int,
        username: str | None = None,
        first_name: str | None = None,
    ) -> UserRecord:
        """Register a new user or update an existing user's profile and last_seen_at."""
        now = now_baghdad_str()
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            )
            existing = await cursor.fetchone()
            if existing is None:
                await conn.execute(
                    """
                    INSERT INTO users (user_id, username, first_name, is_active, created_at, last_seen_at)
                    VALUES (?, ?, ?, 1, ?, ?)
                    """,
                    (user_id, username, first_name, now, now),
                )
                created_at = now
            else:
                created_at = existing["created_at"]
                await conn.execute(
                    """
                    UPDATE users
                    SET username = COALESCE(?, username),
                        first_name = COALESCE(?, first_name),
                        is_active = 1,
                        last_seen_at = ?
                    WHERE user_id = ?
                    """,
                    (username, first_name, now, user_id),
                )
            await conn.commit()
            return UserRecord(
                user_id=user_id,
                username=username,
                first_name=first_name,
                is_active=True,
                created_at=created_at,
                last_seen_at=now,
            )

    async def get_user(self, user_id: int) -> UserRecord | None:
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            )
            row = await cursor.fetchone()
            if row is None:
                return None
            return UserRecord(
                user_id=row["user_id"],
                username=row["username"],
                first_name=row["first_name"],
                is_active=bool(row["is_active"]),
                created_at=row["created_at"],
                last_seen_at=row["last_seen_at"],
            )

    async def set_user_active(self, user_id: int, is_active: bool) -> None:
        async with self._connect() as conn:
            await conn.execute(
                "UPDATE users SET is_active = ? WHERE user_id = ?",
                (1 if is_active else 0, user_id),
            )
            await conn.commit()

    async def get_all_active_user_ids(self) -> list[int]:
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT user_id FROM users WHERE is_active = 1 ORDER BY created_at ASC"
            )
            rows = await cursor.fetchall()
            return [int(r["user_id"]) for r in rows]

    # -------------------------------------------------------------------------
    # Prices & History CRUD
    # -------------------------------------------------------------------------
    @staticmethod
    def _row_to_price(row: aiosqlite.Row) -> PriceRecord:
        return PriceRecord(
            code=row["code"],
            category=row["category"],
            price=float(row["price"]),
            previous_price=float(row["previous_price"]),
            unit_currency=row["unit_currency"],
            source=row["source"],
            updated_at=row["updated_at"],
        )

    async def get_price(self, code: str) -> PriceRecord | None:
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM prices WHERE code = ?", (code.upper(),)
            )
            row = await cursor.fetchone()
            return self._row_to_price(row) if row else None

    async def get_all_prices(
        self, category: str | None = None
    ) -> dict[str, PriceRecord]:
        """Return ordered dict of PriceRecord matching ASSETS display order."""
        async with self._connect() as conn:
            if category:
                cursor = await conn.execute(
                    "SELECT * FROM prices WHERE category = ?", (category,)
                )
            else:
                cursor = await conn.execute("SELECT * FROM prices")
            rows = await cursor.fetchall()
            by_code = {r["code"]: self._row_to_price(r) for r in rows}

        ordered: dict[str, PriceRecord] = {}
        for code in ASSETS:
            if code in by_code:
                ordered[code] = by_code[code]
        for code, rec in by_code.items():
            if code not in ordered:
                ordered[code] = rec
        return ordered

    async def get_prices_map(self) -> dict[str, float]:
        """Return simple {code: current_price} dictionary."""
        records = await self.get_all_prices()
        return {code: rec.price for code, rec in records.items()}

    async def update_price(
        self, code: str, new_price: float, source: str = "api"
    ) -> PriceRecord:
        """Update a single asset price and record price_history if changed."""
        result = await self.update_prices_bulk({code: new_price}, source=source)
        return result[code.upper()]

    async def update_prices_bulk(
        self, updates: dict[str, float], source: str = "api"
    ) -> dict[str, PriceRecord]:
        """Update multiple asset prices atomically and log changes to price_history."""
        now = now_baghdad_str()
        updated_records: dict[str, PriceRecord] = {}

        async with self._connect() as conn:
            for raw_code, new_val in updates.items():
                code = raw_code.upper()
                if code not in ASSETS:
                    continue
                meta = ASSETS[code]
                price_f = float(new_val)

                cursor = await conn.execute(
                    "SELECT * FROM prices WHERE code = ?", (code,)
                )
                existing = await cursor.fetchone()

                if existing is None:
                    prev_price = price_f
                    await conn.execute(
                        """
                        INSERT INTO prices (code, category, price, previous_price, unit_currency, source, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            code,
                            meta.category,
                            price_f,
                            prev_price,
                            meta.unit_currency,
                            source,
                            now,
                        ),
                    )
                    await conn.execute(
                        """
                        INSERT INTO price_history (code, price, source, recorded_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (code, price_f, source, now),
                    )
                else:
                    old_price = float(existing["price"])
                    old_prev = float(existing["previous_price"])
                    old_source = existing["source"]

                    # When hydrating from initial static 'seed' to real live 'api',
                    # reset previous_price to price_f so we don't show a fake delta against static seed values.
                    if old_source == "seed" and source == "api":
                        prev_price = price_f
                    else:
                        prev_price = (
                            old_price
                            if abs(price_f - old_price) > 1e-6
                            else old_prev
                        )

                    new_source = (
                        source
                        if source == "admin"
                        or old_source == "seed"
                        or abs(price_f - old_price) > 1e-6
                        else old_source
                    )

                    await conn.execute(
                        """
                        UPDATE prices
                        SET price = ?, previous_price = ?, source = ?, updated_at = ?
                        WHERE code = ?
                        """,
                        (price_f, prev_price, new_source, now, code),
                    )
                    if abs(price_f - old_price) > 1e-6 or source == "admin":
                        await conn.execute(
                            """
                            INSERT INTO price_history (code, price, source, recorded_at)
                            VALUES (?, ?, ?, ?)
                            """,
                            (code, price_f, source, now),
                        )

                updated_records[code] = PriceRecord(
                    code=code,
                    category=meta.category,
                    price=price_f,
                    previous_price=prev_price,
                    unit_currency=meta.unit_currency,
                    source=source,
                    updated_at=now,
                )
            await conn.commit()

        return updated_records

    async def get_price_history(
        self, code: str, limit: int = 10
    ) -> list[tuple[float, str, str]]:
        """Return recent history entries [(price, source, recorded_at)] for an asset."""
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                SELECT price, source, recorded_at
                FROM price_history
                WHERE code = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (code.upper(), limit),
            )
            rows = await cursor.fetchall()
            return [(float(r["price"]), r["source"], r["recorded_at"]) for r in rows]

    # -------------------------------------------------------------------------
    # Alerts CRUD
    # -------------------------------------------------------------------------
    @staticmethod
    def _row_to_alert(row: aiosqlite.Row) -> AlertRecord:
        return AlertRecord(
            id=int(row["id"]),
            user_id=int(row["user_id"]),
            asset_code=row["asset_code"],
            condition=row["condition"],
            target_price=float(row["target_price"]),
            created_price=float(row["created_price"]),
            is_active=bool(row["is_active"]),
            is_triggered=bool(row["is_triggered"]),
            created_at=row["created_at"],
            triggered_at=row["triggered_at"],
        )

    async def count_user_active_alerts(self, user_id: int) -> int:
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM alerts
                WHERE user_id = ? AND is_active = 1 AND is_triggered = 0
                """,
                (user_id,),
            )
            row = await cursor.fetchone()
            return int(row["cnt"]) if row else 0

    async def create_alert(
        self,
        user_id: int,
        asset_code: str,
        condition: str,
        target_price: float,
        created_price: float,
        max_alerts: int = 5,
    ) -> AlertRecord:
        """Create a new price alert for a user, enforcing max_alerts limit."""
        if condition not in (">=", "<="):
            raise ValueError(f"Invalid alert condition: {condition}")
        code = asset_code.upper()
        if code not in ASSETS:
            raise ValueError(f"Unknown asset code: {code}")

        now = now_baghdad_str()
        async with self._connect() as conn:
            # Ensure user exists in users table for FK integrity
            cursor = await conn.execute(
                "SELECT user_id FROM users WHERE user_id = ?", (user_id,)
            )
            if await cursor.fetchone() is None:
                await conn.execute(
                    """
                    INSERT INTO users (user_id, username, first_name, is_active, created_at, last_seen_at)
                    VALUES (?, NULL, NULL, 1, ?, ?)
                    """,
                    (user_id, now, now),
                )

            cursor = await conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM alerts
                WHERE user_id = ? AND is_active = 1 AND is_triggered = 0
                """,
                (user_id,),
            )
            row = await cursor.fetchone()
            active_count = int(row["cnt"]) if row else 0
            if active_count >= max_alerts:
                raise MaxAlertsExceededError(max_alerts)

            cursor = await conn.execute(
                """
                INSERT INTO alerts (
                    user_id, asset_code, condition, target_price, created_price,
                    is_active, is_triggered, created_at, triggered_at
                )
                VALUES (?, ?, ?, ?, ?, 1, 0, ?, NULL)
                """,
                (user_id, code, condition, float(target_price), float(created_price), now),
            )
            alert_id = int(cursor.lastrowid)
            await conn.commit()

        return AlertRecord(
            id=alert_id,
            user_id=user_id,
            asset_code=code,
            condition=condition,
            target_price=float(target_price),
            created_price=float(created_price),
            is_active=True,
            is_triggered=False,
            created_at=now,
            triggered_at=None,
        )

    async def get_alert_by_id(self, alert_id: int) -> AlertRecord | None:
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM alerts WHERE id = ?", (alert_id,)
            )
            row = await cursor.fetchone()
            return self._row_to_alert(row) if row else None

    async def get_user_active_alerts(self, user_id: int) -> list[AlertRecord]:
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                SELECT * FROM alerts
                WHERE user_id = ? AND is_active = 1 AND is_triggered = 0
                ORDER BY id ASC
                """,
                (user_id,),
            )
            rows = await cursor.fetchall()
            return [self._row_to_alert(r) for r in rows]

    async def get_all_active_alerts(self) -> list[AlertRecord]:
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                SELECT * FROM alerts
                WHERE is_active = 1 AND is_triggered = 0
                ORDER BY id ASC
                """
            )
            rows = await cursor.fetchall()
            return [self._row_to_alert(r) for r in rows]

    async def mark_alert_triggered(self, alert_id: int) -> bool:
        """Atomically mark an alert as triggered so it cannot fire twice."""
        now = now_baghdad_str()
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                UPDATE alerts
                SET is_triggered = 1, is_active = 0, triggered_at = ?
                WHERE id = ? AND is_active = 1 AND is_triggered = 0
                """,
                (now, alert_id),
            )
            await conn.commit()
            return cursor.rowcount > 0

    async def reactivate_alert(
        self,
        alert_id: int,
        user_id: int,
        current_price: float,
        max_alerts: int = 5,
    ) -> AlertRecord | None:
        """Re-activate a previously triggered alert for the same user."""
        now = now_baghdad_str()
        async with self._connect() as conn:
            cursor = await conn.execute(
                "SELECT * FROM alerts WHERE id = ? AND user_id = ?",
                (alert_id, user_id),
            )
            row = await cursor.fetchone()
            if row is None:
                return None

            if not row["is_active"] or row["is_triggered"]:
                cnt_cursor = await conn.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM alerts
                    WHERE user_id = ? AND is_active = 1 AND is_triggered = 0
                    """,
                    (user_id,),
                )
                cnt_row = await cnt_cursor.fetchone()
                if (int(cnt_row["cnt"]) if cnt_row else 0) >= max_alerts:
                    raise MaxAlertsExceededError(max_alerts)

            await conn.execute(
                """
                UPDATE alerts
                SET is_active = 1,
                    is_triggered = 0,
                    created_price = ?,
                    created_at = ?,
                    triggered_at = NULL
                WHERE id = ? AND user_id = ?
                """,
                (float(current_price), now, alert_id, user_id),
            )
            await conn.commit()

            cursor = await conn.execute(
                "SELECT * FROM alerts WHERE id = ?", (alert_id,)
            )
            updated = await cursor.fetchone()
            return self._row_to_alert(updated) if updated else None

    async def delete_alert(
        self, alert_id: int, user_id: int | None = None
    ) -> bool:
        """Delete an alert by ID (optionally scoped to user_id)."""
        async with self._connect() as conn:
            if user_id is not None:
                cursor = await conn.execute(
                    "DELETE FROM alerts WHERE id = ? AND user_id = ?",
                    (alert_id, user_id),
                )
            else:
                cursor = await conn.execute(
                    "DELETE FROM alerts WHERE id = ?", (alert_id,)
                )
            await conn.commit()
            return cursor.rowcount > 0

    # -------------------------------------------------------------------------
    # Bot Statistics
    # -------------------------------------------------------------------------
    async def get_stats(self) -> BotStats:
        async with self._connect() as conn:
            c1 = await conn.execute("SELECT COUNT(*) AS cnt FROM users")
            total_users = int((await c1.fetchone())["cnt"])

            c2 = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE is_active = 1"
            )
            active_users = int((await c2.fetchone())["cnt"])

            c3 = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM alerts WHERE is_active = 1 AND is_triggered = 0"
            )
            active_alerts = int((await c3.fetchone())["cnt"])

            c4 = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM alerts WHERE is_triggered = 1"
            )
            triggered_alerts = int((await c4.fetchone())["cnt"])

            c5 = await conn.execute(
                "SELECT MAX(updated_at) AS last_upd FROM prices"
            )
            last_upd_row = await c5.fetchone()
            last_price_update = last_upd_row["last_upd"] if last_upd_row else None

            return BotStats(
                total_users=total_users,
                active_users=active_users,
                active_alerts=active_alerts,
                triggered_alerts=triggered_alerts,
                last_price_update=last_price_update,
            )
