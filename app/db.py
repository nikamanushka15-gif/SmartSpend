"""Database helpers supporting local SQLite and production PostgreSQL (DATABASE_URL)."""

import re
import sqlite3
from pathlib import Path
import click
from flask import current_app, g

from app.constants import DEFAULT_EXPENSE_CATEGORIES, DEFAULT_INCOME_SOURCES

# Tables where application reads cursor.lastrowid after INSERT
_TABLES_WITH_ID = frozenset(
    {
        "users",
        "expense_groups",
        "split_expenses",
        "recurring_occurrences",
        "transactions",
        "whatsapp_delivery_log",
    }
)


def normalize_database_url(raw_url: str | None) -> str:
    """Normalize Render/Heroku 'postgres://' URLs to psycopg-compatible 'postgresql://'."""
    url = (raw_url or "").strip()
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


def is_postgres_url(raw_url: str | None) -> bool:
    """Return True when DATABASE_URL points to PostgreSQL."""
    return normalize_database_url(raw_url).startswith("postgresql://")


def translate_sqlite_to_postgres(sql: str) -> str:
    """
    Translate the small, controlled subset of SQLite syntax used across SmartSpend
    into valid PostgreSQL SQL:
    - datetime('now') -> UTC 'YYYY-MM-DD HH24:MI:SS' text (matches SQLite format)
    - INSERT OR IGNORE INTO ... -> INSERT INTO ... ON CONFLICT DO NOTHING
    - LIKE ? -> ILIKE ? (matches SQLite case-insensitive search)
    - ? placeholders -> %s
    - Append RETURNING id for INSERTs into known id-keyed tables when needed
    """
    query = sql.strip()
    query = re.sub(
        r"datetime\(\s*'now'\s*\)",
        "to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')",
        query,
        flags=re.IGNORECASE,
    )

    is_insert_or_ignore = False
    if re.match(r"^INSERT\s+OR\s+IGNORE\s+INTO\b", query, flags=re.IGNORECASE):
        query = re.sub(
            r"^INSERT\s+OR\s+IGNORE\s+INTO\b",
            "INSERT INTO",
            query,
            count=1,
            flags=re.IGNORECASE,
        )
        is_insert_or_ignore = True

    # Match SQLite case-insensitive LIKE behavior in PostgreSQL
    query = re.sub(r"\bLIKE\s+\?", "ILIKE ?", query, flags=re.IGNORECASE)

    if is_insert_or_ignore and "ON CONFLICT" not in query.upper():
        query = query.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"

    insert_match = re.match(r"^INSERT\s+INTO\s+([A-Za-z_][A-Za-z0-9_]*)\b", query, flags=re.IGNORECASE)
    if (
        insert_match
        and insert_match.group(1).lower() in _TABLES_WITH_ID
        and "RETURNING" not in query.upper()
    ):
        query = query.rstrip().rstrip(";") + " RETURNING id"

    # Replace positional ? placeholders with psycopg %s placeholders
    query = query.replace("?", "%s")
    return query


class PostgresCursor:
    """Thin cursor wrapper exposing sqlite3-compatible rowcount and lastrowid."""

    def __init__(self, cursor, returning_id: bool = False) -> None:
        self._cursor = cursor
        self._lastrowid = None
        if returning_id:
            row = self._cursor.fetchone()
            if row is not None:
                self._lastrowid = row["id"]

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    @property
    def lastrowid(self):
        return self._lastrowid

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()


class PostgresConnection:
    """Thin psycopg3 wrapper providing the same execute/commit/close API as sqlite3.Connection."""

    is_postgres = True

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, sql: str, params=()) -> PostgresCursor:
        pg_sql = translate_sqlite_to_postgres(sql)
        returning_id = bool(re.search(r"\bRETURNING\s+id\s*$", pg_sql, flags=re.IGNORECASE))
        cur = self._conn.cursor()
        if params:
            cur.execute(pg_sql, tuple(params))
        else:
            cur.execute(pg_sql)
        return PostgresCursor(cur, returning_id=returning_id)

    def executescript(self, sql_script: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute(sql_script)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()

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
    (
        7,
        "phase4e_whatsapp_link_codes",
        """
        CREATE TABLE IF NOT EXISTS whatsapp_link_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            code_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            used_at TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_wa_link_codes_user
            ON whatsapp_link_codes (user_id, created_at DESC);
        """,
    ),
    (
        9,
        "phase5_price_watches",
        """
        CREATE TABLE IF NOT EXISTS price_watches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            query TEXT NOT NULL,
            product_title TEXT NOT NULL,
            seller TEXT NOT NULL,
            product_link TEXT NOT NULL DEFAULT '',
            target_price REAL NOT NULL CHECK (target_price > 0),
            last_checked_price REAL,
            last_checked_at TEXT,
            last_status TEXT NOT NULL DEFAULT 'pending' CHECK (
                last_status IN (
                    'pending',
                    'above_target',
                    'target_reached',
                    'not_found',
                    'not_connected',
                    'error',
                    'rate_limited',
                    'demo_disabled'
                )
            ),
            last_error TEXT NOT NULL DEFAULT '',
            alerted_price REAL,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_price_watches_user
            ON price_watches (user_id, is_active, created_at DESC);
        """,
    ),
]


def get_db():
    """Return a per-request DB connection: PostgreSQL if DATABASE_URL is set, else local SQLite."""
    if "db" not in g:
        db_url = normalize_database_url(current_app.config.get("DATABASE_URL"))
        if db_url.startswith("postgresql://"):
            import psycopg
            from psycopg.rows import dict_row

            raw_conn = psycopg.connect(db_url, row_factory=dict_row)
            g.db = PostgresConnection(raw_conn)
        else:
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
    """Close the DB connection at the end of the request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _is_postgres(db) -> bool:
    return bool(getattr(db, "is_postgres", False))


def _table_exists(db, table_name: str) -> bool:
    if _is_postgres(db):
        row = db.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = ?",
            (table_name,),
        ).fetchone()
        return row is not None
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _ensure_column(db, table: str, column: str, definition: str) -> None:
    """Safely add a column to an existing table if it is missing."""
    if _is_postgres(db):
        row = db.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = ? AND column_name = ?",
            (table, column),
        ).fetchone()
        if row is None:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        return
    cols = {row["name"] for row in db.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def run_migrations(db) -> list[str]:
    """Apply any unapplied versioned migrations safely without losing existing data."""
    if _is_postgres(db):
        # PostgreSQL schema file includes all tables, indexes, and constraints through v6 idempotently
        pg_schema = Path(__file__).resolve().parent / "schema_postgres.sql"
        db.executescript(pg_schema.read_text(encoding="utf-8"))
        # Ensure is_demo exists on existing PostgreSQL databases before recording v8
        if _table_exists(db, "users"):
            _ensure_column(db, "users", "is_demo", "INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1))")
        versions = [
            (1, "initial_phase1_schema"),
            (2, "phase2a_budgets_and_notifications"),
            (3, "phase2b_savings_goals"),
            (4, "phase3a_recurring_and_splits"),
            (5, "phase4c_whatsapp_and_password_reset"),
            (6, "phase4d_whatsapp_chat_webhook"),
            (7, "phase4e_whatsapp_link_codes"),
            (8, "phase5_demo_accounts"),
            (9, "phase5_price_watches"),
        ]
        newly_applied: list[str] = []
        for ver, name in versions:
            cur = db.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, name) VALUES (?, ?)",
                (ver, name),
            )
            if cur.rowcount > 0:
                newly_applied.append(f"{ver}:{name}")
        db.commit()
        return newly_applied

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
    newly_applied = []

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

    # Migration 8: safe idempotent is_demo column for isolated demo accounts
    if 8 not in applied and _table_exists(db, "users"):
        _ensure_column(db, "users", "is_demo", "INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1))")
        db.execute(
            "INSERT OR IGNORE INTO schema_migrations (version, name) VALUES (8, 'phase5_demo_accounts')"
        )
        applied.add(8)
        newly_applied.append("8:phase5_demo_accounts")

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


def seed_default_categories(db) -> None:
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
    if not _is_postgres(db):
        # If this is an existing Phase 1 SQLite database, migrate it safely BEFORE running full schema.sql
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
