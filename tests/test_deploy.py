"""Tests for Render deployment prep: Postgres adapter, production config, and Brevo HTTPS email."""

import ast
import os
from pathlib import Path
import re
import sys
import types
from unittest.mock import MagicMock, patch

import pytest
import requests

from app.config import ProductionConfig
from app.db import (
    _TABLES_WITH_ID,
    get_db,
    is_postgres_url,
    normalize_database_url,
    translate_sqlite_to_postgres,
)
from app.services.email_service import (
    get_email_provider,
    is_brevo_configured,
    is_email_configured,
    send_password_reset_email,
)


def test_postgres_url_normalization_and_sql_translation():
    assert normalize_database_url("postgres://u:p@host:5432/db") == "postgresql://u:p@host:5432/db"
    assert normalize_database_url("postgresql://u:p@host:5432/db") == "postgresql://u:p@host:5432/db"
    assert normalize_database_url("") == ""
    assert is_postgres_url("postgres://u:p@host/db") is True
    assert is_postgres_url("postgresql://u:p@host/db") is True
    assert is_postgres_url("") is False

    # datetime('now') -> UTC formatted text matching SQLite
    upd = translate_sqlite_to_postgres("UPDATE users SET updated_at = datetime('now') WHERE id = ?")
    assert "to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')" in upd
    assert "WHERE id = %s" in upd

    # INSERT INTO users -> RETURNING id
    ins_user = translate_sqlite_to_postgres(
        "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?)"
    )
    assert ins_user.endswith("RETURNING id")
    assert "(%s, %s, %s)" in ins_user

    # INSERT OR IGNORE INTO categories -> ON CONFLICT DO NOTHING (no RETURNING id)
    ins_cat = translate_sqlite_to_postgres(
        "INSERT OR IGNORE INTO categories (user_id, name, kind, color, is_default) VALUES (NULL, ?, 'expense', ?, 1)"
    )
    assert "ON CONFLICT DO NOTHING" in ins_cat
    assert "RETURNING" not in ins_cat

    # INSERT OR IGNORE INTO whatsapp_processed_messages (no id column) -> NO RETURNING id
    ins_msg = translate_sqlite_to_postgres(
        "INSERT OR IGNORE INTO whatsapp_processed_messages (message_id, sender_masked, user_id) VALUES (?, ?, ?)"
    )
    assert "ON CONFLICT DO NOTHING" in ins_msg
    assert "RETURNING" not in ins_msg

    # INSERT OR IGNORE INTO recurring_occurrences -> ON CONFLICT DO NOTHING BEFORE RETURNING id
    ins_occ = translate_sqlite_to_postgres(
        "INSERT OR IGNORE INTO recurring_occurrences (recurring_id, user_id, due_date, amount) VALUES (?, ?, ?, ?)"
    )
    assert "ON CONFLICT DO NOTHING RETURNING id" in ins_occ

    # LIKE ? -> ILIKE %s for case-insensitive search parity with SQLite
    like_sql = translate_sqlite_to_postgres("SELECT * FROM transactions t WHERE t.title LIKE ? OR t.notes LIKE ?")
    assert "t.title ILIKE %s OR t.notes ILIKE %s" in like_sql


def test_postgres_schema_file_has_no_sqlite_only_syntax():
    schema_sql = (Path(__file__).resolve().parent.parent / "app" / "schema_postgres.sql").read_text(encoding="utf-8")
    assert "AUTOINCREMENT" not in schema_sql
    assert "COLLATE NOCASE" not in schema_sql
    assert "PRAGMA" not in schema_sql
    assert "GLOB " not in schema_sql
    assert "datetime('now')" not in schema_sql

    for tbl in (
        "schema_migrations",
        "users",
        "user_settings",
        "categories",
        "transactions",
        "budgets",
        "notifications",
        "savings_goals",
        "savings_contributions",
        "recurring_expenses",
        "recurring_occurrences",
        "expense_groups",
        "group_members",
        "split_expenses",
        "expense_shares",
        "settlements",
        "whatsapp_preferences",
        "whatsapp_delivery_log",
        "password_reset_tokens",
        "whatsapp_processed_messages",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {tbl}" in schema_sql


def test_production_config_disables_debug():
    assert ProductionConfig.DEBUG is False


def test_brevo_https_password_reset_flow_and_error_handling(client, app, auth_helpers):
    auth_helpers["register"](full_name="<b>Alice</b>", email="brevo@example.com", password="OldPassword1")
    token = auth_helpers["get_csrf"]("/settings")

    app.config["BREVO_API_KEY"] = "brevo-secret-key-never-leak"
    app.config["BREVO_SENDER_EMAIL"] = "noreply@smartspend.example"
    app.config["BREVO_SENDER_NAME"] = "SmartSpend"
    app.config["SMTP_HOST"] = "smtp.should-not-be-used.example"
    app.config["SMTP_FROM_EMAIL"] = "smtp@smartspend.example"

    assert is_brevo_configured(app.config) is True
    assert is_email_configured(app.config) is True
    assert get_email_provider(app.config) == "brevo"

    # Settings page displays Brevo HTTPS API status
    settings_html = client.get("/settings").data.decode("utf-8")
    assert "Connected (Brevo HTTPS API)" in settings_html
    assert "brevo-secret-key-never-leak" not in settings_html

    client.post("/logout", data={"csrf_token": token})
    fp_csrf = auth_helpers["get_csrf"]("/forgot-password")

    ok_resp = MagicMock()
    ok_resp.status_code = 201
    with (
        patch("app.services.email_service.requests.post", return_value=ok_resp) as mock_post,
        patch("app.services.email_service.smtplib.SMTP") as mock_smtp,
    ):
        r = client.post(
            "/forgot-password",
            data={"csrf_token": fp_csrf, "email": "brevo@example.com"},
            follow_redirects=True,
        )
        assert r.status_code == 200
        assert b"If an account with that email exists" in r.data
        mock_smtp.assert_not_called()
        assert mock_post.call_count == 1
        assert mock_post.call_args.args[0] == "https://api.brevo.com/v3/smtp/email"
        assert mock_post.call_args.kwargs["headers"]["api-key"] == "brevo-secret-key-never-leak"
        payload = mock_post.call_args.kwargs["json"]
        assert payload["sender"] == {"name": "SmartSpend", "email": "noreply@smartspend.example"}
        assert payload["to"][0]["email"] == "brevo@example.com"
        # HTML-escaped full name prevents HTML injection in reset email
        assert "&lt;b&gt;Alice&lt;/b&gt;" in payload["htmlContent"]
        assert "<b>Alice</b>" not in payload["htmlContent"]

        match = re.search(r"/reset-password/([A-Za-z0-9_\-]+)", payload["textContent"])
        assert match is not None
        reset_token = match.group(1)

    # One-time token works once and rejects reuse
    reset_csrf = auth_helpers["get_csrf"](f"/reset-password/{reset_token}")
    r_done = client.post(
        f"/reset-password/{reset_token}",
        data={"csrf_token": reset_csrf, "password": "NewPassword9", "confirm_password": "NewPassword9"},
        follow_redirects=True,
    )
    assert b"reset successfully" in r_done.data.lower()
    assert client.get(f"/reset-password/{reset_token}").status_code == 400

    # Failure handling never leaks BREVO_API_KEY
    with patch("app.services.email_service.requests.post", side_effect=requests.Timeout("timeout")):
        fail = send_password_reset_email(
            "brevo@example.com", "Alice", "https://example.com/reset/x", 30, app.config
        )
        assert fail["ok"] is False
        assert fail["provider"] == "brevo"
        assert "brevo-secret-key-never-leak" not in fail["error"]


def test_get_db_selects_postgres_when_database_url_set(app):
    fake_raw_conn = MagicMock()
    fake_psycopg = types.ModuleType("psycopg")
    fake_psycopg.connect = MagicMock(return_value=fake_raw_conn)
    fake_rows = types.ModuleType("psycopg.rows")
    fake_rows.dict_row = object()

    with (
        patch.dict(sys.modules, {"psycopg": fake_psycopg, "psycopg.rows": fake_rows}),
        patch.dict(app.config, {"DATABASE_URL": "postgres://user:pass@render-host:5432/smartspend"}),
    ):
        with app.app_context():
            db = get_db()
            assert getattr(db, "is_postgres", False) is True
            fake_psycopg.connect.assert_called_once_with(
                "postgresql://user:pass@render-host:5432/smartspend",
                row_factory=fake_rows.dict_row,
            )


def test_category_breakdown_and_analytics_strict_group_by_parity(client, app, auth_helpers):
    """Ensure GROUP BY queries aggregate c.color cleanly and merge same-name categories."""
    from datetime import date
    from app.services.analytics import get_analytics_payload
    from app.services.finance import get_expense_category_breakdown, get_monthly_series

    today = date.today().isoformat()
    auth_helpers["register"](email="grp@example.com")

    with app.app_context():
        db = get_db()
        uid = db.execute("SELECT id FROM users WHERE email = 'grp@example.com'").fetchone()["id"]
        # Create two custom categories or simulate deleted old category + new same-name category
        db.execute(
            "INSERT INTO categories (user_id, name, kind, color, is_default) VALUES (?, 'Snacks', 'expense', '#ff0000', 0)",
            (uid,),
        )
        cat_id = db.execute(
            "SELECT id FROM categories WHERE user_id = ? AND name = 'Snacks'", (uid,)
        ).fetchone()["id"]
        db.execute(
            """
            INSERT INTO transactions (user_id, category_id, type, title, amount, category_name, tx_date, payment_method)
            VALUES (?, ?, 'expense', 'Chips', 120, 'Snacks', ?, 'UPI')
            """,
            (uid, cat_id, today),
        )
        # Historical row whose category_id is NULL (deleted earlier) with same category_name
        db.execute(
            """
            INSERT INTO transactions (user_id, category_id, type, title, amount, category_name, tx_date, payment_method)
            VALUES (?, NULL, 'expense', 'Old Chips', 80, 'Snacks', ?, 'Cash')
            """,
            (uid, today),
        )
        db.commit()

        for scope in ("month", "all"):
            rows = get_expense_category_breakdown(db, uid, scope=scope)
            assert len(rows) == 1
            assert rows[0]["name"] == "Snacks"
            assert rows[0]["total"] == 200.0
            assert rows[0]["count"] == 2
            assert rows[0]["color"] == "#ff0000"

        series = get_monthly_series(db, uid, months=3)
        assert series["has_data"] is True
        assert series["expenses"][-1] == 200.0

        analytics = get_analytics_payload(db, uid, date_from=today, date_to=today)
        assert len(analytics["categories"]) == 1
        assert analytics["categories"][0]["total"] == 200.0
        assert analytics["categories"][0]["color"] == "#ff0000"


def test_all_app_sql_queries_free_of_postgres_incompatibilities():
    """Static guard ensuring no SQLite-only SQL functions or unaggregated c.color GROUP BYs creep back."""
    banned = re.compile(
        r"\b(ifnull|iif|group_concat|julianday|strftime|insert\s+or\s+replace|replace\s+into|"
        r"last_insert_rowid|collate\s+nocase|glob)\b",
        re.IGNORECASE,
    )
    app_dir = Path(__file__).resolve().parent.parent / "app"
    for py_file in sorted(app_dir.rglob("*.py")):
        if py_file.name == "db.py":
            continue
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                sql = node.value
                upper = sql.upper()
                if not any(k in upper for k in ("SELECT ", "INSERT ", "UPDATE ", "DELETE ")):
                    continue
                assert not banned.search(sql), f"SQLite-only token in {py_file}:{node.lineno}: {sql[:120]}"
                if "GROUP BY" in upper and "C.COLOR" in upper:
                    assert "MAX(C.COLOR)" in upper or "MIN(C.COLOR)" in upper, (
                        f"Ungrouped c.color in {py_file}:{node.lineno}"
                    )
                if "GROUP BY YM" in upper:
                    raise AssertionError(f"Alias GROUP BY ym in {py_file}:{node.lineno}")

    # Every table where .lastrowid is read must be in _TABLES_WITH_ID for Postgres RETURNING id
    assert {"users", "expense_groups", "split_expenses", "recurring_occurrences", "transactions", "whatsapp_delivery_log"}.issubset(
        _TABLES_WITH_ID
    )
    for tbl in _TABLES_WITH_ID:
        pg = translate_sqlite_to_postgres(f"INSERT INTO {tbl} (col) VALUES (?)")
        assert pg.endswith("RETURNING id"), f"Missing RETURNING id for {tbl}: {pg}"


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not configured")
def test_live_postgres_dashboard_and_analytics_queries():
    """Runs against TEST_DATABASE_URL ONLY (never DATABASE_URL) when configured."""
    from datetime import date
    from app import create_app
    from app.services.analytics import get_analytics_payload
    from app.services.finance import get_expense_category_breakdown, get_monthly_series

    test_pg_url = os.environ["TEST_DATABASE_URL"]
    pg_app = create_app("testing", {"DATABASE_URL": test_pg_url, "CSRF_ENABLED": False})
    today = date.today().isoformat()
    with pg_app.app_context():
        db = get_db()
        assert getattr(db, "is_postgres", False) is True
        uid = db.execute("SELECT id FROM users WHERE email = ?", ("pg_test@example.com",)).fetchone()
        if uid is None:
            cur = db.execute(
                "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?)",
                ("PG Test", "pg_test@example.com", "hash"),
            )
            user_id = cur.lastrowid
            db.commit()
        else:
            user_id = uid["id"]
        get_expense_category_breakdown(db, user_id, scope="month")
        get_expense_category_breakdown(db, user_id, scope="all")
        get_monthly_series(db, user_id, months=6)
        get_analytics_payload(db, user_id, date_from=today, date_to=today)
