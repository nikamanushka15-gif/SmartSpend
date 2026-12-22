"""SQLite database helpers, safe schema initialization, and versioned migrations."""

import sqlite3
from pathlib import Path
import click
from flask import current_app, g

from app.constants import DEFAULT_EXPENSE_CATEGORIES, DEFAULT_INCOME_SOURCES

# Ordered, idempotent SQL migrations applied safely on startup and via CLI.
# Each entry is (version, name, sql_script).
MIGRATIONS: list[tuple[int, str, str]] = [
    (
        2,
        "phase2a_budgets_and_notifications",
        """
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

        CREATE UNIQUE INDEX IF NOT EXISTS idx_budgets_unique_scope
            ON budgets (user_id, period_month, COALESCE(category_id, 0));

        CREATE INDEX IF NOT EXISTS idx_budgets_user_period
            ON budgets (user_id, period_month);

        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            budget_id INTEGER,
            notif_type TEXT NOT NULL CHECK (notif_type IN ('budget_warning', 'budget_exceeded', 'system')),
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            severity TEXT NOT NULL DEFAULT 'info' CHECK (severity IN ('info', 'warning', 'danger', 'success')),
            period_month TEXT,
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
        """,
    ),
    (
        3,
        "phase2b_savings_goals",
        """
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
        """,
    ),
    (
        4,
        "phase3a_recurring_and_splits",
        """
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

        CREATE UNIQUE INDEX IF NOT EXISTS idx_recurring_occ_unique
            ON recurring_occurrences (recurring_id, due_date);

        CREATE INDEX IF NOT EXISTS idx_recurring_occ_user
            ON recurring_occurrences (user_id, due_date DESC);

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
        """,
    ),
    (
        5,
        "phase4c_whatsapp_and_password_reset",
        """
        CREATE TABLE IF NOT EXISTS whatsapp_preferences (
            user_id INTEGER PRIMARY KEY,
            phone_number TEXT NOT NULL DEFAULT '',
            is_verified INTEGER NOT NULL DEFAULT 0 CHECK (is_verified IN (0, 1)),
            verified_at TEXT,
            otp_hash TEXT,
            otp_expires_at TEXT,
            otp_attempts INTEGER NOT NULL DEFAULT 0,
            opted_in INTEGER NOT NULL DEFAULT 0 CHECK (opted_in IN (0, 1)),
            opted_in_at TEXT,
            daily_summary INTEGER NOT NULL DEFAULT 0 CHECK (daily_summary IN (0, 1)),
            budget_80 INTEGER NOT NULL DEFAULT 0 CHECK (budget_80 IN (0, 1)),
            budget_exceeded INTEGER NOT NULL DEFAULT 0 CHECK (budget_exceeded IN (0, 1)),
            recurring_reminder INTEGER NOT NULL DEFAULT 0 CHECK (recurring_reminder IN (0, 1)),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS whatsapp_delivery_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            alert_type TEXT NOT NULL CHECK (
                alert_type IN (
                    'verification_otp',
                    'daily_summary',
                    'budget_80',
                    'budget_exceeded',
                    'recurring_reminder'
                )
            ),
            template_name TEXT NOT NULL,
            recipient_masked TEXT NOT NULL,
            dedup_key TEXT,
            status TEXT NOT NULL CHECK (status IN ('pending', 'sent', 'failed', 'not_connected', 'skipped')),
            provider_message_id TEXT,
            http_status INTEGER,
            error_message TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_wa_delivery_dedup
            ON whatsapp_delivery_log (user_id, dedup_key)
            WHERE dedup_key IS NOT NULL;

        CREATE INDEX IF NOT EXISTS idx_wa_delivery_user
            ON whatsapp_delivery_log (user_id, created_at DESC, id DESC);

        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            used_at TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_pw_reset_user
            ON password_reset_tokens (user_id, created_at DESC);
        """,
    ),
    (
        6,
        "phase4d_whatsapp_chat_webhook",
        """
        CREATE TABLE IF NOT EXISTS whatsapp_processed_messages (
            message_id TEXT PRIMARY KEY,
            sender_masked TEXT NOT NULL,
            user_id INTEGER,
            processed_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
        );

        CREATE INDEX IF NOT EXISTS idx_wa_processed_user
            ON whatsapp_processed_messages (user_id, processed_at DESC);

        -- Safely rebuild whatsapp_delivery_log so alert_type allows 'chat_reply'
        CREATE TABLE IF NOT EXISTS whatsapp_delivery_log_v6 (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            alert_type TEXT NOT NULL CHECK (
                alert_type IN (
                    'verification_otp',
                    'daily_summary',
                    'budget_80',
                    'budget_exceeded',
                    'recurring_reminder',
                    'chat_reply'
                )
            ),
            template_name TEXT NOT NULL,
            recipient_masked TEXT NOT NULL,
            dedup_key TEXT,
            status TEXT NOT NULL CHECK (status IN ('pending', 'sent', 'failed', 'not_connected', 'skipped')),
            provider_message_id TEXT,
            http_status INTEGER,
            error_message TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        INSERT INTO whatsapp_delivery_log_v6
            (id, user_id, alert_type, template_name, recipient_masked, dedup_key,
             status, provider_message_id, http_status, error_message, created_at)
        SELECT id, user_id, alert_type, template_name, recipient_masked, dedup_key,
               status, provider_message_id, http_status, error_message, created_at
        FROM whatsapp_delivery_log;

        DROP TABLE whatsapp_delivery_log;
        ALTER TABLE whatsapp_delivery_log_v6 RENAME TO whatsapp_delivery_log;

        CREATE UNIQUE INDEX IF NOT EXISTS idx_wa_delivery_dedup
            ON whatsapp_delivery_log (user_id, dedup_key)
            WHERE dedup_key IS NOT NULL;

        CREATE INDEX IF NOT EXISTS idx_wa_delivery_user
            ON whatsapp_delivery_log (user_id, created_at DESC, id DESC);
        """,
    ),
]


def get_db() -> sqlite3.Connection:
    """Return a per-request SQLite connection with foreign keys enabled."""
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE_PATH"])
        db_path.parent.mkdir(parents=True, exist_ok=True)

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        # SQLite disables foreign key enforcement unless set per connection.
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        g.db = conn

    return g.db


def close_db(error=None) -> None:
    """Close the SQLite connection at the end of the request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _ensure_column(db: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    """Safely add a column to an existing table if it is missing."""
    cols = {row["name"] for row in db.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def run_migrations(db: sqlite3.Connection) -> list[str]:
    """Apply any unapplied versioned migrations safely without losing existing data."""
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )

    applied_rows = db.execute("SELECT version FROM schema_migrations").fetchall()
    applied = {int(r["version"]) for r in applied_rows}
    newly_applied: list[str] = []

    # Record baseline Phase 1 schema as version 1 if core tables exist
    if 1 not in applied and _table_exists(db, "users") and _table_exists(db, "transactions"):
        db.execute(
            "INSERT OR IGNORE INTO schema_migrations (version, name) VALUES (1, 'initial_phase1_schema')"
        )
        applied.add(1)
        newly_applied.append("1:initial_phase1_schema")

    # Safety check for legacy user_settings columns
    if _table_exists(db, "user_settings"):
        _ensure_column(db, "user_settings", "currency", "TEXT NOT NULL DEFAULT 'INR'")
        _ensure_column(db, "user_settings", "date_format", "TEXT NOT NULL DEFAULT 'YYYY-MM-DD'")
        _ensure_column(db, "user_settings", "theme", "TEXT NOT NULL DEFAULT 'dark'")

    for version, name, sql_script in MIGRATIONS:
        if version not in applied:
            db.executescript(sql_script)
            db.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                (version, name),
            )
            newly_applied.append(f"{version}:{name}")

    db.commit()
    return newly_applied


def seed_default_categories(db: sqlite3.Connection) -> None:
    """Insert default expense categories and income sources idempotently."""
    for name, color in DEFAULT_EXPENSE_CATEGORIES:
        db.execute(
            """
            INSERT OR IGNORE INTO categories (user_id, name, kind, color, is_default)
            VALUES (NULL, ?, 'expense', ?, 1)
            """,
            (name, color),
        )

    for name, color in DEFAULT_INCOME_SOURCES:
        db.execute(
            """
            INSERT OR IGNORE INTO categories (user_id, name, kind, color, is_default)
            VALUES (NULL, ?, 'income', ?, 1)
            """,
            (name, color),
        )

    db.commit()


def init_db() -> None:
    """Create tables if missing, run safe migrations, and seed default categories."""
    db = get_db()
    # If this is an existing Phase 1 database, migrate it safely BEFORE running full schema.sql
    is_fresh = not _table_exists(db, "users")
    if is_fresh:
        schema_path = Path(__file__).resolve().parent / "schema.sql"
        db.executescript(schema_path.read_text(encoding="utf-8"))

    run_migrations(db)
    seed_default_categories(db)


@click.command("init-db")
def init_db_command() -> None:
    """CLI command: flask init-db."""
    init_db()
    click.echo("Initialized and migrated the SmartSpend database.")


@click.command("migrate-db")
def migrate_db_command() -> None:
    """CLI command: flask migrate-db."""
    applied = run_migrations(get_db())
    if applied:
        click.echo(f"Applied migrations: {', '.join(applied)}")
    else:
        click.echo("Database schema is already up to date.")


def init_app(app) -> None:
    """Register database teardown and CLI commands on the Flask app."""
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(migrate_db_command)

    # Ensure schema exists and is migrated safely on startup.
    with app.app_context():
        init_db()
