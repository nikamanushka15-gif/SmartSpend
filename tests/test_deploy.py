"""Tests for Render deployment prep: Postgres adapter, production config, and Brevo HTTPS email."""

from pathlib import Path
import re
import sys
import types
from unittest.mock import MagicMock, patch

import requests

from app.config import ProductionConfig
from app.db import (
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
