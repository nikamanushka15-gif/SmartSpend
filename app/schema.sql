-- SmartSpend Initial Database Schema (Phase 1)
-- Foreign keys are enabled on every SQLite connection in app/db.py.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS user_settings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    currency TEXT NOT NULL DEFAULT 'INR' CHECK (currency IN ('INR', 'USD', 'EUR', 'GBP')),
    date_format TEXT NOT NULL DEFAULT 'YYYY-MM-DD',
    theme TEXT NOT NULL DEFAULT 'dark',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    -- NULL user_id represents global default categories shared by all users
    user_id INTEGER,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('expense', 'income')),
    color TEXT NOT NULL DEFAULT '#38bdf8',
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Prevent duplicate category names (case-insensitive) per scope (global vs user) and kind
CREATE UNIQUE INDEX IF NOT EXISTS idx_categories_unique_name
    ON categories (COALESCE(user_id, 0), lower(name), kind);

CREATE INDEX IF NOT EXISTS idx_categories_user_kind
    ON categories (user_id, kind);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category_id INTEGER,
    type TEXT NOT NULL CHECK (type IN ('income', 'expense')),
    title TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    -- Snapshot category/source name so deleting a custom category never corrupts history
    category_name TEXT NOT NULL,
    tx_date TEXT NOT NULL,
    payment_method TEXT NOT NULL DEFAULT 'UPI',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (category_id) REFERENCES categories (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_transactions_user_date
    ON transactions (user_id, tx_date DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_transactions_user_type_date
    ON transactions (user_id, type, tx_date DESC);

CREATE INDEX IF NOT EXISTS idx_transactions_user_category
    ON transactions (user_id, category_id);
