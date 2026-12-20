"""SQLite database helpers and safe schema initialization."""

import sqlite3
from pathlib import Path
import click
from flask import current_app, g

from app.constants import DEFAULT_EXPENSE_CATEGORIES, DEFAULT_INCOME_SOURCES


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
    """Create tables from schema.sql and seed default categories."""
    db = get_db()
    schema_path = Path(__file__).resolve().parent / "schema.sql"
    schema_sql = schema_path.read_text(encoding="utf-8")
    db.executescript(schema_sql)
    seed_default_categories(db)


@click.command("init-db")
def init_db_command() -> None:
    """CLI command: flask init-db."""
    init_db()
    click.echo("Initialized the SmartSpend database.")


def init_app(app) -> None:
    """Register database teardown and CLI command on the Flask app."""
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)

    # Ensure schema exists safely on startup (idempotent IF NOT EXISTS).
    with app.app_context():
        init_db()
