-- SmartSpend Database Schema (Phase 1 + Phase 2A)
-- Foreign keys are enabled on every SQLite connection in app/db.py.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);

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

-- Phase 2A: Budgets (overall monthly when category_id IS NULL, or category-wise)
CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category_id INTEGER,
    name TEXT NOT NULL,
    period_month TEXT NOT NULL CHECK (period_month GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
    amount REAL NOT NULL CHECK (amount > 0),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (category_id) REFERENCES categories (id) ON DELETE CASCADE
);

-- At most one overall budget and one budget per category per user per month
CREATE UNIQUE INDEX IF NOT EXISTS idx_budgets_unique_scope
    ON budgets (user_id, period_month, COALESCE(category_id, 0));

CREATE INDEX IF NOT EXISTS idx_budgets_user_period
    ON budgets (user_id, period_month);

-- Phase 2A: In-app Notification Center
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    budget_id INTEGER,
    notif_type TEXT NOT NULL CHECK (notif_type IN ('budget_warning', 'budget_exceeded', 'system')),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'info' CHECK (severity IN ('info', 'warning', 'danger', 'success')),
    period_month TEXT,
    -- Dedup key prevents duplicate notifications for the same budget, period, and threshold
    dedup_key TEXT,
    is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    read_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (budget_id) REFERENCES budgets (id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_unique_dedup
    ON notifications (user_id, dedup_key)
    WHERE dedup_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_notifications_user_read
    ON notifications (user_id, is_read, created_at DESC, id DESC);

-- Phase 2B: Savings Goals & Contributions
CREATE TABLE IF NOT EXISTS savings_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    target_amount REAL NOT NULL CHECK (target_amount > 0),
    target_date TEXT,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_savings_goals_user
    ON savings_goals (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS savings_contributions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    contribution_date TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (goal_id) REFERENCES savings_goals (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_savings_contrib_goal
    ON savings_contributions (goal_id, contribution_date DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_savings_contrib_user
    ON savings_contributions (user_id, contribution_date DESC);

-- Phase 3A: Recurring Expenses (schedules separate from generated occurrences)
CREATE TABLE IF NOT EXISTS recurring_expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category_id INTEGER,
    title TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    category_name TEXT NOT NULL,
    payment_method TEXT NOT NULL DEFAULT 'UPI',
    frequency TEXT NOT NULL CHECK (frequency IN ('daily', 'weekly', 'monthly', 'yearly')),
    start_date TEXT NOT NULL,
    next_due_date TEXT NOT NULL,
    anchor_day INTEGER NOT NULL CHECK (anchor_day >= 1 AND anchor_day <= 31),
    reminder_days_before INTEGER NOT NULL DEFAULT 2 CHECK (reminder_days_before >= 0 AND reminder_days_before <= 30),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'cancelled')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (category_id) REFERENCES categories (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_recurring_user_status_due
    ON recurring_expenses (user_id, status, next_due_date);

CREATE TABLE IF NOT EXISTS recurring_occurrences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recurring_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    due_date TEXT NOT NULL,
    transaction_id INTEGER,
    amount REAL NOT NULL CHECK (amount > 0),
    processed_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (recurring_id) REFERENCES recurring_expenses (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (transaction_id) REFERENCES transactions (id) ON DELETE SET NULL
);

-- Hard database guarantee: the same scheduled occurrence can NEVER be generated twice
CREATE UNIQUE INDEX IF NOT EXISTS idx_recurring_occ_unique
    ON recurring_occurrences (recurring_id, due_date);

CREATE INDEX IF NOT EXISTS idx_recurring_occ_user
    ON recurring_occurrences (user_id, due_date DESC);

-- Phase 3A: Split Expenses (groups, members, shared expenses, shares, settlements)
CREATE TABLE IF NOT EXISTS expense_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_expense_groups_user
    ON expense_groups (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS group_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    contact TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (group_id) REFERENCES expense_groups (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_group_members_unique_name
    ON group_members (group_id, lower(name));

CREATE INDEX IF NOT EXISTS idx_group_members_user
    ON group_members (user_id, group_id);

CREATE TABLE IF NOT EXISTS split_expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    paid_by_member_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    split_type TEXT NOT NULL CHECK (split_type IN ('equal', 'custom')),
    expense_date TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (group_id) REFERENCES expense_groups (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (paid_by_member_id) REFERENCES group_members (id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_split_expenses_group_date
    ON split_expenses (group_id, expense_date DESC, id DESC);

CREATE TABLE IF NOT EXISTS expense_shares (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    split_expense_id INTEGER NOT NULL,
    member_id INTEGER NOT NULL,
    share_amount REAL NOT NULL CHECK (share_amount >= 0),
    FOREIGN KEY (split_expense_id) REFERENCES split_expenses (id) ON DELETE CASCADE,
    FOREIGN KEY (member_id) REFERENCES group_members (id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_expense_shares_unique
    ON expense_shares (split_expense_id, member_id);

CREATE TABLE IF NOT EXISTS settlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    from_member_id INTEGER NOT NULL,
    to_member_id INTEGER NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    settlement_date TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    is_settled INTEGER NOT NULL DEFAULT 1 CHECK (is_settled IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (from_member_id != to_member_id),
    FOREIGN KEY (group_id) REFERENCES expense_groups (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (from_member_id) REFERENCES group_members (id) ON DELETE RESTRICT,
    FOREIGN KEY (to_member_id) REFERENCES group_members (id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_settlements_group_date
    ON settlements (group_id, settlement_date DESC, id DESC);
