"""SQLite schema DDL statements for users, prices, price_history, and alerts."""

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prices (
    code TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    price REAL NOT NULL,
    previous_price REAL NOT NULL,
    unit_currency TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'seed',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL,
    price REAL NOT NULL,
    source TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    FOREIGN KEY (code) REFERENCES prices(code)
);

CREATE INDEX IF NOT EXISTS idx_price_history_code_time
    ON price_history(code, recorded_at DESC);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    asset_code TEXT NOT NULL,
    condition TEXT NOT NULL CHECK(condition IN ('>=', '<=')),
    target_price REAL NOT NULL,
    created_price REAL NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    is_triggered INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    triggered_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    FOREIGN KEY (asset_code) REFERENCES prices(code)
);

CREATE INDEX IF NOT EXISTS idx_alerts_active
    ON alerts(is_active, is_triggered, asset_code);

CREATE INDEX IF NOT EXISTS idx_alerts_user
    ON alerts(user_id, is_active, is_triggered);
"""
