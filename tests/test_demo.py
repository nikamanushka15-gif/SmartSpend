"""Tests for isolated per-visitor demo accounts with email, WhatsApp & paid APIs disabled."""

import sqlite3
from unittest.mock import MagicMock, patch

from app import create_app
from app.db import get_db
from app.services.demo import cleanup_stale_demo_accounts, demo_rate_limiter
from app.services.whatsapp import send_user_whatsapp_alert


def test_demo_buttons_present_on_landing_and_login(client):
    landing_html = client.get("/").data.decode("utf-8")
    assert 'action="/demo"' in landing_html
    assert "Try Demo" in landing_html

    login_html = client.get("/login").data.decode("utf-8")
    assert 'action="/demo"' in login_html
    assert "Try Demo Account" in login_html


def test_demo_account_requires_csrf_and_seeds_realistic_isolated_data(client, app, auth_helpers):
    demo_rate_limiter.reset()
    assert client.post("/demo").status_code == 403

    csrf_a = auth_helpers["get_csrf"]("/")
    res_a = client.post("/demo", data={"csrf_token": csrf_a}, follow_redirects=True)
    assert res_a.status_code == 200
    html_a = res_a.data.decode("utf-8")
    assert "Demo Account:" in html_a
    assert "Total Balance" in html_a
    # Recent transactions on Dashboard show the latest seeded items; full list includes Monthly Stipend
    assert "Running Shoes" in html_a
    assert "Monthly Stipend" in client.get("/transactions").data.decode("utf-8")

    # All major pages render with real seeded demo data
    for path in (
        "/transactions",
        "/budgets",
        "/analytics",
        "/savings",
        "/recurring",
        "/splits",
        "/calendar",
        "/reports",
        "/notifications",
        "/shopping",
        "/assistant",
        "/settings",
    ):
        assert client.get(path).status_code == 200, f"Demo failed on {path}"

    with app.app_context():
        db = get_db()
        user_a = db.execute("SELECT id, email, is_demo FROM users ORDER BY id DESC LIMIT 1").fetchone()
        uid_a = int(user_a["id"])
        assert user_a["is_demo"] == 1
        assert db.execute("SELECT COUNT(*) AS c FROM transactions WHERE user_id = ?", (uid_a,)).fetchone()["c"] >= 18
        assert db.execute("SELECT COUNT(*) AS c FROM budgets WHERE user_id = ?", (uid_a,)).fetchone()["c"] == 3
        assert db.execute("SELECT COUNT(*) AS c FROM savings_goals WHERE user_id = ?", (uid_a,)).fetchone()["c"] == 2
        assert db.execute("SELECT COUNT(*) AS c FROM recurring_expenses WHERE user_id = ?", (uid_a,)).fetchone()["c"] == 2
        assert db.execute("SELECT COUNT(*) AS c FROM expense_groups WHERE user_id = ?", (uid_a,)).fetchone()["c"] == 1

        # Add a private transaction in Demo A
        db.execute(
            """
            INSERT INTO transactions (user_id, type, title, amount, category_name, tx_date, payment_method)
            VALUES (?, 'expense', 'VisitorAPrivateItem', 123, 'Food', date('now'), 'UPI')
            """,
            (uid_a,),
        )
        db.commit()

    # Exit Demo A and start Demo B -> must be a brand-new isolated account!
    logout_csrf = auth_helpers["get_csrf"]("/")
    client.post("/logout", data={"csrf_token": logout_csrf})
    csrf_b = auth_helpers["get_csrf"]("/")
    res_b = client.post("/demo", data={"csrf_token": csrf_b}, follow_redirects=True)
    assert res_b.status_code == 200
    assert b"VisitorAPrivateItem" not in client.get("/transactions").data

    with app.app_context():
        db = get_db()
        demo_count = db.execute("SELECT COUNT(*) AS c FROM users WHERE is_demo = 1").fetchone()["c"]
        assert demo_count == 2


def test_demo_account_disables_email_whatsapp_and_paid_apis(client, app, auth_helpers):
    demo_rate_limiter.reset()
    app.config["GEMINI_API_KEY"] = "fake-gemini-key"
    app.config["SERPAPI_API_KEY"] = "fake-serpapi-key"
    app.config["WHATSAPP_ACCESS_TOKEN"] = "fake-wa-token"
    app.config["WHATSAPP_PHONE_NUMBER_ID"] = "1234567890"
    app.config["WHATSAPP_BUSINESS_NUMBER"] = "919000012345"
    app.config["BREVO_API_KEY"] = "fake-brevo-key"
    app.config["BREVO_SENDER_EMAIL"] = "noreply@example.com"

    csrf = auth_helpers["get_csrf"]("/")
    client.post("/demo", data={"csrf_token": csrf}, follow_redirects=True)

    with app.app_context():
        db = get_db()
        demo_row = db.execute("SELECT id, email FROM users WHERE is_demo = 1").fetchone()
        demo_uid = int(demo_row["id"])
        demo_email = demo_row["email"]

    # 1. Gemini AI API must NEVER be called for demo user (uses rule-based fallback)
    api_csrf = auth_helpers["get_csrf"]("/assistant")
    with patch("app.services.assistant.call_gemini_api") as mock_gemini:
        ai_res = client.post(
            "/api/assistant/ask",
            json={"question": "How much did I spend this month?"},
            headers={"X-CSRF-Token": api_csrf},
        )
        assert ai_res.status_code == 200
        ai_data = ai_res.get_json()
        assert ai_data["mode"] == "fallback"
        assert "demo account" in ai_data["fallback_reason"].lower()
        mock_gemini.assert_not_called()

    # 2. SerpApi online shopping must NEVER be called for demo user
    with patch("app.services.shopping.requests.get") as mock_serp:
        sh_res = client.post(
            "/api/shopping/online",
            json={"query": "laptop"},
            headers={"X-CSRF-Token": api_csrf},
        )
        assert sh_res.status_code == 200
        sh_data = sh_res.get_json()
        assert sh_data["status"] == "demo_disabled"
        assert sh_data["connected"] is False
        mock_serp.assert_not_called()

    # 3. WhatsApp linking, OTP, daily summary & background alert must ALL be blocked
    with patch("app.services.whatsapp.requests.post") as mock_wa:
        client.post("/settings/whatsapp/connect-link", data={"csrf_token": api_csrf}, follow_redirects=True)
        client.post(
            "/settings/whatsapp/verify-request",
            data={"csrf_token": api_csrf, "phone_number": "+919876543210"},
            follow_redirects=True,
        )
        client.post("/settings/whatsapp/daily-summary", data={"csrf_token": api_csrf}, follow_redirects=True)
        with app.app_context():
            svc_res = send_user_whatsapp_alert(
                get_db(),
                user_id=demo_uid,
                alert_type="daily_summary",
                template_name="smartspend_daily_summary",
                body_params=["a", "b", "c", "d"],
                dedup_key="wa:demo_guard",
                config=app.config,
            )
            assert svc_res["ok"] is False
            assert svc_res["status"] == "skipped"
        mock_wa.assert_not_called()

    # 4. Password reset email (Brevo/SMTP) must NEVER be sent for demo email
    client.post("/logout", data={"csrf_token": api_csrf})
    fp_csrf = auth_helpers["get_csrf"]("/forgot-password")
    with (
        patch("app.services.email_service.requests.post") as mock_brevo,
        patch("app.services.email_service.smtplib.SMTP") as mock_smtp,
    ):
        r_fp = client.post(
            "/forgot-password",
            data={"csrf_token": fp_csrf, "email": demo_email},
            follow_redirects=True,
        )
        assert r_fp.status_code == 200
        mock_brevo.assert_not_called()
        mock_smtp.assert_not_called()


def test_migration_v8_adds_is_demo_without_losing_users_and_cleanup(tmp_path):
    db_file = tmp_path / "legacy_v7.db"
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT, email TEXT UNIQUE, password_hash TEXT, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE user_settings (user_id INTEGER PRIMARY KEY, currency TEXT DEFAULT 'INR', date_format TEXT DEFAULT 'YYYY-MM-DD', theme TEXT DEFAULT 'dark');
        CREATE TABLE transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER);
        CREATE TABLE categories (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT, kind TEXT, color TEXT, is_default INTEGER DEFAULT 0);
        CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT DEFAULT (datetime('now')));
        INSERT INTO schema_migrations (version, name) VALUES (1,'v1'),(2,'v2'),(3,'v3'),(4,'v4'),(5,'v5'),(6,'v6'),(7,'v7');
        INSERT INTO users (full_name, email, password_hash) VALUES ('Real User', 'real@example.com', 'h');
        """
    )
    conn.commit()
    conn.close()

    test_app = create_app("testing", {"DATABASE_PATH": str(db_file)})
    with test_app.app_context():
        db = get_db()
        real = db.execute("SELECT email, is_demo FROM users WHERE email = 'real@example.com'").fetchone()
        assert real["is_demo"] == 0

        # Stale demo account gets cleaned up while real user stays untouched
        db.execute(
            "INSERT INTO users (full_name, email, password_hash, is_demo, created_at) VALUES ('Old Demo', 'old@demo.local', 'h', 1, '2020-01-01 00:00:00')"
        )
        db.commit()
        removed = cleanup_stale_demo_accounts(db, max_age_hours=24)
        assert removed == 1
        assert db.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 1
