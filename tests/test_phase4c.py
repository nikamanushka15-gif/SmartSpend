"""Tests for Phase 4C: Meta WhatsApp Cloud API & SMTP one-time password reset."""

from datetime import date, datetime, timedelta, timezone
import re
import sqlite3
from unittest.mock import MagicMock, patch

import requests

from app.db import get_db, run_migrations
from app.services.budgets import sync_budget_notifications
from app.services.email_service import (
    consume_reset_token_and_update_password,
    create_password_reset_token,
    hash_reset_token,
    verify_reset_token,
)
from app.services.recurring import process_due_recurring
from app.services.whatsapp import (
    get_recent_deliveries,
    get_whatsapp_preferences,
    normalize_phone_number,
    send_daily_summary_for_user,
    send_user_whatsapp_alert,
)


def _enable_whatsapp_config(app):
    app.config["WHATSAPP_ACCESS_TOKEN"] = "meta-secret-token-never-leak"
    app.config["WHATSAPP_PHONE_NUMBER_ID"] = "123456789012345"
    app.config["WHATSAPP_API_VERSION"] = "v27.0"
    app.config["WHATSAPP_TEMPLATE_LANG"] = "en_US"


def _meta_ok_response(msg_id: str = "wamid.test123"):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"messages": [{"id": msg_id}]}
    return resp


def test_phone_normalization():
    assert normalize_phone_number("+91 98765-43210") == ("919876543210", None)
    assert normalize_phone_number("919876543210") == ("919876543210", None)
    assert normalize_phone_number("12345")[0] == ""
    assert normalize_phone_number("abc")[0] == ""


def test_whatsapp_not_connected_never_simulates_success(client, app, auth_helpers):
    app.config["WHATSAPP_ACCESS_TOKEN"] = ""
    app.config["WHATSAPP_PHONE_NUMBER_ID"] = ""
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/settings")

    page = client.get("/settings").data.decode("utf-8")
    assert "Not connected" in page
    assert "meta-secret-token" not in page

    with patch("app.services.whatsapp.requests.post") as mock_post:
        res = client.post(
            "/settings/whatsapp/verify-request",
            data={"csrf_token": token, "phone_number": "+919876543210"},
            follow_redirects=True,
        )
        assert res.status_code == 200
        assert b"Not connected" in res.data
        mock_post.assert_not_called()

    with app.app_context():
        db = get_db()
        user_id = db.execute("SELECT id FROM users").fetchone()["id"]
        prefs = get_whatsapp_preferences(db, user_id)
        assert prefs["is_verified"] is False
        assert prefs["has_pending_otp"] is False
        assert prefs["opted_in"] is False


def test_whatsapp_verify_otp_opt_in_toggles_and_disconnect(client, app, auth_helpers):
    _enable_whatsapp_config(app)
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/settings")

    # Request verification code with fixed OTP so we can test wrong + valid OTP
    with (
        patch("app.services.whatsapp.secrets.randbelow", return_value=246810),
        patch("app.services.whatsapp.requests.post", return_value=_meta_ok_response("wamid.otp1")) as mock_post,
    ):
        r = client.post(
            "/settings/whatsapp/verify-request",
            data={"csrf_token": token, "phone_number": "+91 98765 43210"},
            follow_redirects=True,
        )
        assert r.status_code == 200
        assert b"Verification code sent" in r.data
        assert "meta-secret-token-never-leak" not in r.data.decode("utf-8")

        # Verify Meta Cloud API endpoint, Bearer header, and template payload
        call_url = mock_post.call_args.args[0]
        assert call_url == "https://graph.facebook.com/v27.0/123456789012345/messages"
        assert mock_post.call_args.kwargs["headers"]["Authorization"] == "Bearer meta-secret-token-never-leak"
        payload = mock_post.call_args.kwargs["json"]
        assert payload["messaging_product"] == "whatsapp"
        assert payload["to"] == "919876543210"
        assert payload["type"] == "template"
        assert payload["template"]["name"] == "smartspend_verification_otp"
        assert payload["template"]["language"]["code"] == "en_US"
        components = payload["template"]["components"]
        assert components[0] == {
            "type": "body",
            "parameters": [{"type": "text", "text": "246810"}],
        }
        assert components[1] == {
            "type": "button",
            "sub_type": "url",
            "index": "0",
            "parameters": [{"type": "text", "text": "246810"}],
        }

    # Verify WHATSAPP_OTP_TEMPLATE_LANG override is respected from config/.env
    app.config["WHATSAPP_OTP_TEMPLATE_LANG"] = "en"
    with (
        patch("app.services.whatsapp.secrets.randbelow", return_value=246810),
        patch("app.services.whatsapp.requests.post", return_value=_meta_ok_response("wamid.otp2")) as mock_post,
    ):
        client.post(
            "/settings/whatsapp/verify-request",
            data={"csrf_token": token, "phone_number": "+91 98765 43210"},
            follow_redirects=True,
        )
        assert mock_post.call_args.kwargs["json"]["template"]["language"]["code"] == "en"
    app.config["WHATSAPP_OTP_TEMPLATE_LANG"] = "en_US"

    # Raw OTP must NOT be stored in plain text in SQLite
    with app.app_context():
        db = get_db()
        row = db.execute("SELECT otp_hash, is_verified FROM whatsapp_preferences").fetchone()
        assert row["otp_hash"] is not None
        assert "246810" not in row["otp_hash"]
        assert row["is_verified"] == 0

    # Cannot opt in BEFORE verification
    r_opt_early = client.post(
        "/settings/whatsapp/preferences",
        data={"csrf_token": token, "opted_in": "on", "daily_summary": "on"},
        follow_redirects=True,
    )
    assert b"Verify your WhatsApp number" in r_opt_early.data

    # Wrong OTP fails and increments attempts
    r_bad = client.post(
        "/settings/whatsapp/verify-confirm",
        data={"csrf_token": token, "otp_code": "111111"},
        follow_redirects=True,
    )
    assert b"Incorrect verification code" in r_bad.data

    # Correct OTP verifies number
    r_ok = client.post(
        "/settings/whatsapp/verify-confirm",
        data={"csrf_token": token, "otp_code": "246810"},
        follow_redirects=True,
    )
    assert b"WhatsApp number verified" in r_ok.data

    # Save opt-in and per-notification toggles
    r_prefs = client.post(
        "/settings/whatsapp/preferences",
        data={
            "csrf_token": token,
            "opted_in": "on",
            "daily_summary": "on",
            "budget_80": "on",
            "budget_exceeded": "on",
        },
        follow_redirects=True,
    )
    assert b"preferences saved" in r_prefs.data.lower()

    with app.app_context():
        db = get_db()
        uid = db.execute("SELECT id FROM users").fetchone()["id"]
        prefs = get_whatsapp_preferences(db, uid)
        assert prefs["is_verified"] is True
        assert prefs["opted_in"] is True
        assert prefs["daily_summary"] is True
        assert prefs["budget_80"] is True
        assert prefs["budget_exceeded"] is True
        assert prefs["recurring_reminder"] is False

    # Disconnect clears phone, verification, opt-in, and all toggles
    r_disc = client.post(
        "/settings/whatsapp/disconnect",
        data={"csrf_token": token},
        follow_redirects=True,
    )
    assert b"disconnected" in r_disc.data.lower()

    with app.app_context():
        db = get_db()
        uid = db.execute("SELECT id FROM users").fetchone()["id"]
        prefs = get_whatsapp_preferences(db, uid)
        assert prefs["phone_number"] == ""
        assert prefs["is_verified"] is False
        assert prefs["opted_in"] is False
        assert prefs["daily_summary"] is False


def test_whatsapp_alerts_opt_in_gate_dedup_and_failure_handling(client, app, auth_helpers):
    _enable_whatsapp_config(app)
    auth_helpers["register"](email="alerts@example.com")

    today = date.today().isoformat()
    ym = today[:7]

    with app.app_context():
        db = get_db()
        uid = db.execute("SELECT id FROM users WHERE email = 'alerts@example.com'").fetchone()["id"]
        food_cat = db.execute("SELECT id FROM categories WHERE name = 'Food' AND is_default = 1").fetchone()["id"]

        # Create verified phone WITHOUT opt-in first
        db.execute(
            """
            INSERT INTO whatsapp_preferences
                (user_id, phone_number, is_verified, verified_at, opted_in,
                 daily_summary, budget_80, budget_exceeded, recurring_reminder)
            VALUES (?, '919999888877', 1, datetime('now'), 0, 1, 1, 1, 1)
            """,
            (uid,),
        )
        # Seed a budget + expense at 85%
        db.execute(
            "INSERT INTO budgets (user_id, category_id, name, period_month, amount) VALUES (?, ?, 'Food Budget', ?, 1000)",
            (uid, food_cat, ym),
        )
        db.execute(
            """
            INSERT INTO transactions (user_id, type, title, amount, category_id, category_name, tx_date, payment_method)
            VALUES (?, 'expense', 'Groceries', 850, ?, 'Food', ?, 'UPI')
            """,
            (uid, food_cat, today),
        )
        db.execute(
            """
            INSERT INTO transactions (user_id, type, title, amount, category_name, tx_date, payment_method)
            VALUES (?, 'income', 'Allowance', 2000, 'Pocket Money', ?, 'UPI')
            """,
            (uid, today),
        )
        # Recurring reminder due tomorrow
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        db.execute(
            """
            INSERT INTO recurring_expenses
                (user_id, category_id, title, amount, category_name, payment_method,
                 frequency, start_date, next_due_date, anchor_day, reminder_days_before, status)
            VALUES (?, ?, 'Internet Plan', 699, 'Bills', 'UPI', 'monthly', ?, ?, ?, 2, 'active')
            """,
            (uid, food_cat, tomorrow, tomorrow, int(tomorrow[-2:])),
        )
        db.commit()

        # NO messages sent while opted_in = 0
        with patch("app.services.whatsapp.requests.post") as mock_post:
            res_skip = send_daily_summary_for_user(db, uid, config=app.config, target_date=today)
            assert res_skip["ok"] is False
            assert res_skip["status"] == "skipped"
            mock_post.assert_not_called()

        # Now opt in!
        db.execute("UPDATE whatsapp_preferences SET opted_in = 1, opted_in_at = datetime('now') WHERE user_id = ?", (uid,))
        db.commit()

        # Budget 80%, recurring reminder, and daily summary each send ONCE — duplicates blocked!
        with patch("app.services.whatsapp.requests.post", return_value=_meta_ok_response("wamid.a1")) as mock_post:
            sync_budget_notifications(db, uid, period_month=ym)
            sync_budget_notifications(db, uid, period_month=ym)  # duplicate!
            assert mock_post.call_count == 1
            b80_params = mock_post.call_args.kwargs["json"]["template"]["components"][0]["parameters"]
            assert b80_params[1]["text"] == "80% warning"

            # Recurring reminder
            process_due_recurring(db, uid)
            process_due_recurring(db, uid)  # duplicate!
            assert mock_post.call_count == 2

            # Daily summary
            d1 = send_daily_summary_for_user(db, uid, config=app.config, target_date=today)
            d2 = send_daily_summary_for_user(db, uid, config=app.config, target_date=today)
            assert d1["ok"] is True
            assert d2["status"] == "duplicate"
            assert mock_post.call_count == 3

        # Push budget over 100% -> triggers budget_exceeded alert
        db.execute(
            """
            INSERT INTO transactions (user_id, type, title, amount, category_id, category_name, tx_date, payment_method)
            VALUES (?, 'expense', 'Dinner', 300, ?, 'Food', ?, 'UPI')
            """,
            (uid, food_cat, today),
        )
        db.commit()
        with patch("app.services.whatsapp.requests.post", return_value=_meta_ok_response("wamid.exc")) as mock_post:
            sync_budget_notifications(db, uid, period_month=ym)
            assert mock_post.call_count == 1
            exc_params = mock_post.call_args.kwargs["json"]["template"]["components"][0]["parameters"]
            assert exc_params[1]["text"] == "EXCEEDED"

        # Handle network error gracefully without leaking access token
        with patch("app.services.whatsapp.requests.post", side_effect=requests.Timeout("timeout")):
            fail_res = send_user_whatsapp_alert(
                db,
                user_id=uid,
                alert_type="daily_summary",
                template_name="smartspend_daily_summary",
                body_params=["x", "y", "z", "w"],
                dedup_key="wa:test_fail",
                config=app.config,
            )
            assert fail_res["ok"] is False
            assert fail_res["status"] == "failed"
            assert "meta-secret-token-never-leak" not in fail_res["error"]

        logs = get_recent_deliveries(db, uid, limit=20)
        statuses = {entry["status"] for entry in logs}
        assert "sent" in statuses
        assert "failed" in statuses
        # Full phone number must never appear in delivery log
        assert all("919999888877" not in entry["recipient_masked"] for entry in logs)


def test_whatsapp_cross_user_isolation(client, app, auth_helpers):
    _enable_whatsapp_config(app)
    auth_helpers["register"](email="user_a@example.com")
    token_a = auth_helpers["get_csrf"]("/settings")
    with (
        patch("app.services.whatsapp.secrets.randbelow", return_value=112233),
        patch("app.services.whatsapp.requests.post", return_value=_meta_ok_response("wamid.ua")),
    ):
        client.post("/settings/whatsapp/verify-request", data={"csrf_token": token_a, "phone_number": "+919000000001"})
    client.post("/logout", data={"csrf_token": token_a})

    auth_helpers["register"](email="user_b@example.com")
    html_b = client.get("/settings").data.decode("utf-8")
    assert "0001" not in html_b
    assert "wamid.ua" not in html_b


def test_smtp_password_reset_missing_configured_one_time_and_expiry(client, app, auth_helpers):
    auth_helpers["register"](email="reset@example.com", password="OldPassword1")
    token = auth_helpers["get_csrf"]("/forgot-password")
    client.post("/logout", data={"csrf_token": token})

    # Missing SMTP -> honest Not connected status
    app.config["SMTP_HOST"] = ""
    app.config["SMTP_FROM_EMAIL"] = ""
    fp_html = client.get("/forgot-password").data.decode("utf-8")
    assert "Not connected" in fp_html
    csrf = auth_helpers["get_csrf"]("/forgot-password")
    with patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        r_nc = client.post(
            "/forgot-password",
            data={"csrf_token": csrf, "email": "reset@example.com"},
            follow_redirects=True,
        )
        assert b"not connected" in r_nc.data.lower()
        mock_smtp.assert_not_called()

    # Configure SMTP and capture sent email message
    app.config["SMTP_HOST"] = "smtp.example.com"
    app.config["SMTP_PORT"] = 587
    app.config["SMTP_USERNAME"] = "mailer@example.com"
    app.config["SMTP_PASSWORD"] = "smtp-super-secret"
    app.config["SMTP_FROM_EMAIL"] = "no-reply@example.com"
    app.config["SMTP_USE_TLS"] = True
    app.config["SMTP_USE_SSL"] = False

    captured = []
    smtp_inst = MagicMock()
    smtp_inst.send_message.side_effect = lambda msg: captured.append(msg)
    smtp_cm = MagicMock()
    smtp_cm.__enter__.return_value = smtp_inst
    smtp_cm.__exit__.return_value = False

    with patch("app.services.email_service.smtplib.SMTP", return_value=smtp_cm):
        r_unknown = client.post(
            "/forgot-password",
            data={"csrf_token": csrf, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        r_known = client.post(
            "/forgot-password",
            data={"csrf_token": csrf, "email": "reset@example.com"},
            follow_redirects=True,
        )
        # Same non-enumerating message for unknown and known emails
        assert b"If an account with that email exists" in r_unknown.data
        assert b"If an account with that email exists" in r_known.data
        assert len(captured) == 1

    body = captured[0].get_content()
    match = re.search(r"/reset-password/([A-Za-z0-9_\-]+)", body)
    assert match is not None
    raw_token = match.group(1)

    # DB stores ONLY the SHA-256 hash, never raw token
    with app.app_context():
        db = get_db()
        row = db.execute("SELECT token_hash, used_at FROM password_reset_tokens").fetchone()
        assert row["token_hash"] == hash_reset_token(raw_token)
        assert row["token_hash"] != raw_token
        assert row["used_at"] is None

    # Use token once to reset password
    reset_csrf = auth_helpers["get_csrf"](f"/reset-password/{raw_token}")
    r_reset = client.post(
        f"/reset-password/{raw_token}",
        data={"csrf_token": reset_csrf, "password": "NewPassword9", "confirm_password": "NewPassword9"},
        follow_redirects=True,
    )
    assert r_reset.status_code == 200
    assert b"reset successfully" in r_reset.data.lower()

    # Reusing the SAME token must fail with 400
    r_reuse = client.get(f"/reset-password/{raw_token}")
    assert r_reuse.status_code == 400
    assert b"expired or invalid" in r_reuse.data.lower()

    # New password works; old password fails
    login_csrf = auth_helpers["get_csrf"]("/login")
    r_old = client.post(
        "/login",
        data={"csrf_token": login_csrf, "email": "reset@example.com", "password": "OldPassword1"},
        follow_redirects=True,
    )
    assert b"Invalid email or password" in r_old.data
    r_new = client.post(
        "/login",
        data={"csrf_token": login_csrf, "email": "reset@example.com", "password": "NewPassword9"},
        follow_redirects=True,
    )
    assert b"Welcome back" in r_new.data

    # Expired token rejected and newer token invalidates previous token
    with app.app_context():
        db = get_db()
        uid = db.execute("SELECT id FROM users WHERE email = 'reset@example.com'").fetchone()["id"]
        old_tok = create_password_reset_token(db, uid, expiry_minutes=30)
        new_tok = create_password_reset_token(db, uid, expiry_minutes=30)
        assert verify_reset_token(db, old_tok)[0] is None
        assert verify_reset_token(db, new_tok)[0] is not None

        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        db.execute("UPDATE password_reset_tokens SET expires_at = ? WHERE token_hash = ?", (past, hash_reset_token(new_tok)))
        db.commit()
        assert consume_reset_token_and_update_password(db, new_tok, "AnotherPass1") is False


def test_safe_migration_v5_preserves_existing_data(tmp_path):
    db_file = tmp_path / "legacy_v4.db"
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT, email TEXT UNIQUE, password_hash TEXT, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER);
        CREATE TABLE user_settings (user_id INTEGER PRIMARY KEY, currency TEXT DEFAULT 'INR', date_format TEXT DEFAULT 'YYYY-MM-DD', theme TEXT DEFAULT 'dark');
        CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT DEFAULT (datetime('now')));
        INSERT INTO schema_migrations (version, name) VALUES (1, 'v1'), (2, 'v2'), (3, 'v3'), (4, 'v4');
        INSERT INTO users (full_name, email, password_hash) VALUES ('Keep Me', 'keep@example.com', 'hash');
        """
    )
    conn.commit()

    applied = run_migrations(conn)
    assert "5:phase4c_whatsapp_and_password_reset" in applied
    assert conn.execute("SELECT email FROM users").fetchone()["email"] == "keep@example.com"
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert {"whatsapp_preferences", "whatsapp_delivery_log", "password_reset_tokens"}.issubset(tables)
    conn.close()
