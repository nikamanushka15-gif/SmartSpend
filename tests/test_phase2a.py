"""Tests for Phase 2A: Budgets, Notification Center, Threshold Alerts, Settings, and Migrations."""

from datetime import date
import sqlite3

from app import create_app
from app.db import get_db


def _current_month():
    return date.today().strftime("%Y-%m")


def _today():
    return date.today().isoformat()


def _add_tx(client, token, tx_type, title, amount, category_id, tx_date=None):
    return client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": tx_type,
            "title": title,
            "amount": str(amount),
            "category_id": category_id,
            "tx_date": tx_date or _today(),
            "payment_method": "UPI",
            "next": "/transactions",
        },
        follow_redirects=True,
    )


def test_budgets_crud_and_duplicate_guard(client, app, auth_helpers):
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/budgets")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    month = _current_month()

    # Create overall monthly budget
    res = client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "Monthly Cap", "category_id": "", "period_month": month, "amount": "10000"},
        follow_redirects=True,
    )
    assert b"Monthly Cap" in res.data

    # Duplicate overall budget for same month blocked
    dup_overall = client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "Second Cap", "category_id": "", "period_month": month, "amount": "8000"},
        follow_redirects=True,
    )
    assert b"already have" in dup_overall.data

    # Create category budget
    res_cat = client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "Food Limit", "category_id": food_id, "period_month": month, "amount": "3000"},
        follow_redirects=True,
    )
    assert b"Food Limit" in res_cat.data

    with app.app_context():
        b_id = get_db().execute("SELECT id FROM budgets WHERE name = 'Food Limit'").fetchone()["id"]

    # Edit budget
    edit_res = client.post(
        f"/budgets/{b_id}/edit",
        data={"csrf_token": token, "name": "Groceries Limit", "category_id": food_id, "period_month": month, "amount": "3500"},
        follow_redirects=True,
    )
    assert b"Groceries Limit" in edit_res.data
    assert b"3,500.00" in edit_res.data

    # API GET
    api_res = client.get(f"/api/budgets/{b_id}")
    assert api_res.status_code == 200
    assert api_res.get_json()["amount"] == 3500.0

    # Delete budget
    del_res = client.post(f"/budgets/{b_id}/delete", data={"csrf_token": token}, follow_redirects=True)
    assert b"deleted" in del_res.data
    assert client.get(f"/api/budgets/{b_id}").status_code == 404


def test_budget_real_calculations_and_thresholds_no_duplicates(client, app, auth_helpers):
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/budgets")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    travel_id = auth_helpers["get_category_id"]("Travel", "expense")
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    month = _current_month()

    # Budget: Food = 1000
    client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "Food Budget", "category_id": food_id, "period_month": month, "amount": "1000"},
        follow_redirects=True,
    )

    # Income & other categories & previous month must NOT count toward Food budget
    _add_tx(client, token, "income", "Allowance", "5000", salary_id)
    _add_tx(client, token, "expense", "Bus Pass", "900", travel_id)
    _add_tx(client, token, "expense", "Old Pizza", "950", food_id, tx_date="2020-01-15")

    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) AS c FROM notifications").fetchone()["c"] == 0

    # 799.99 / 1000 -> 79.999%, MUST NOT trigger 80% warning!
    _add_tx(client, token, "expense", "Groceries A", "799.99", food_id)
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) AS c FROM notifications").fetchone()["c"] == 0

    # +0.01 -> 800.00 / 1000 = EXACTLY 80%, triggers 1 warning alert
    _add_tx(client, token, "expense", "Snack", "0.01", food_id)
    with app.app_context():
        rows = get_db().execute("SELECT notif_type FROM notifications ORDER BY id").fetchall()
        assert [r["notif_type"] for r in rows] == ["budget_warning"]

    # +100 -> 900.00 / 1000 (90%), NO duplicate warning!
    _add_tx(client, token, "expense", "Lunch", "100.00", food_id)
    with app.app_context():
        rows = get_db().execute("SELECT notif_type FROM notifications ORDER BY id").fetchall()
        assert [r["notif_type"] for r in rows] == ["budget_warning"]

    # +100 -> 1000.00 / 1000 (100% exact, not exceeded yet), still 1 warning
    _add_tx(client, token, "expense", "Dinner", "100.00", food_id)
    with app.app_context():
        rows = get_db().execute("SELECT notif_type FROM notifications ORDER BY id").fetchall()
        assert [r["notif_type"] for r in rows] == ["budget_warning"]

    # +50 -> 1050.00 / 1000 (105%), triggers 1 exceeded alert!
    _add_tx(client, token, "expense", "Coffee", "50.00", food_id)
    with app.app_context():
        rows = get_db().execute("SELECT notif_type FROM notifications ORDER BY id").fetchall()
        assert [r["notif_type"] for r in rows] == ["budget_warning", "budget_exceeded"]

    # +200 -> 1250.00 / 1000 (125%), NO duplicate exceeded alert!
    _add_tx(client, token, "expense", "Takeout", "200.00", food_id)
    with app.app_context():
        rows = get_db().execute("SELECT notif_type FROM notifications ORDER BY id").fetchall()
        assert [r["notif_type"] for r in rows] == ["budget_warning", "budget_exceeded"]

    # Dashboard shows real budget progress & alert
    dash = client.get("/")
    assert b"Food Budget" in dash.data
    assert b"125.0%" in dash.data
    assert b"Budget Alert" in dash.data


def test_notification_center_read_mark_all_and_clear(client, app, auth_helpers):
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/budgets")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    month = _current_month()

    client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "Food", "category_id": food_id, "period_month": month, "amount": "500"},
        follow_redirects=True,
    )
    # Jump straight to exceeded (120%)
    _add_tx(client, token, "expense", "Big Feast", "600", food_id)

    page = client.get("/notifications")
    assert page.status_code == 200
    assert b"Budget Exceeded: Food" in page.data
    assert b"Unread (1)" in page.data

    with app.app_context():
        nid = get_db().execute("SELECT id FROM notifications").fetchone()["id"]

    # Mark single read
    client.post(f"/notifications/{nid}/read", data={"csrf_token": token}, follow_redirects=True)
    assert b"Unread (0)" in client.get("/notifications").data

    # Add a second alert on overall budget to test mark-all-read & clear
    client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "Overall", "category_id": "", "period_month": month, "amount": "500"},
        follow_redirects=True,
    )
    assert b"Unread (1)" in client.get("/notifications").data

    client.post("/notifications/mark-all-read", data={"csrf_token": token}, follow_redirects=True)
    assert b"Unread (0)" in client.get("/notifications").data

    # Clear read removes all read items
    client.post("/notifications/clear", data={"csrf_token": token, "scope": "read"}, follow_redirects=True)
    assert b"No notifications yet" in client.get("/notifications").data


def test_settings_profile_password_and_preferences(client, auth_helpers):
    auth_helpers["register"](full_name="Priya Nair", email="priya@example.com", password="Password1")
    token = auth_helpers["get_csrf"]("/settings")

    # Update profile
    prof = client.post(
        "/settings/profile",
        data={"csrf_token": token, "full_name": "Priya K Nair", "email": "priya.k@example.com"},
        follow_redirects=True,
    )
    assert b"Profile updated successfully" in prof.data
    assert b"Priya K Nair" in prof.data

    # Preferences: USD, DD/MM/YYYY, light theme
    pref = client.post(
        "/settings/preferences",
        data={"csrf_token": token, "currency": "USD", "date_format": "DD/MM/YYYY", "theme": "light"},
        follow_redirects=True,
    )
    assert b"Preferences saved successfully" in pref.data
    assert b'data-theme="light"' in pref.data
    assert b"USD ($)" in pref.data

    # Add a transaction and verify USD + DD/MM/YYYY formatting on /transactions
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    _add_tx(client, token, "expense", "Bagel", "12.50", food_id, tx_date="2026-12-05")
    tx_page = client.get("/transactions")
    assert b"$12.50" in tx_page.data
    assert b"05/12/2026" in tx_page.data

    # Change password: reject wrong current password
    bad_pw = client.post(
        "/settings/password",
        data={"csrf_token": token, "current_password": "Wrong123", "new_password": "NewPassword9", "confirm_password": "NewPassword9"},
        follow_redirects=True,
    )
    assert b"Current password is incorrect" in bad_pw.data

    # Change password: valid update
    ok_pw = client.post(
        "/settings/password",
        data={"csrf_token": token, "current_password": "Password1", "new_password": "NewPassword9", "confirm_password": "NewPassword9"},
        follow_redirects=True,
    )
    assert b"Password changed successfully" in ok_pw.data

    # Logout & verify new password works
    auth_helpers["logout"]()
    login_res = auth_helpers["login"](email="priya.k@example.com", password="NewPassword9")
    assert b"Welcome back" in login_res.data


def test_cross_user_isolation_for_budgets_and_notifications(client, app, auth_helpers):
    month = _current_month()
    food_id = auth_helpers["get_category_id"]("Food", "expense")

    # Alice creates budget + custom category + triggers exceeded notification
    auth_helpers["register"](full_name="Alice", email="alice2@example.com", password="Password1")
    token_a = auth_helpers["get_csrf"]()
    client.post(
        "/categories/add",
        data={"csrf_token": token_a, "name": "AlicePrivate", "kind": "expense", "color": "#818cf8"},
    )
    client.post(
        "/budgets/add",
        data={"csrf_token": token_a, "name": "Alice Budget", "category_id": food_id, "period_month": month, "amount": "100"},
    )
    _add_tx(client, token_a, "expense", "Alice Lunch", "200", food_id)

    with app.app_context():
        db = get_db()
        alice_budget_id = db.execute("SELECT id FROM budgets WHERE name = 'Alice Budget'").fetchone()["id"]
        alice_notif_id = db.execute("SELECT id FROM notifications").fetchone()["id"]
        alice_cat_id = db.execute("SELECT id FROM categories WHERE name = 'AlicePrivate'").fetchone()["id"]

    auth_helpers["logout"]()

    # Bob logs in
    auth_helpers["register"](full_name="Bob", email="bob2@example.com", password="Password1")
    token_b = auth_helpers["get_csrf"]()

    # Bob cannot see or access Alice's budget or notifications
    assert b"Alice Budget" not in client.get("/budgets").data
    assert b"Alice Budget" not in client.get("/notifications").data
    assert client.get(f"/api/budgets/{alice_budget_id}").status_code == 404

    assert b"Budget not found" in client.post(
        f"/budgets/{alice_budget_id}/delete", data={"csrf_token": token_b}, follow_redirects=True
    ).data
    assert b"Notification not found" in client.post(
        f"/notifications/{alice_notif_id}/delete", data={"csrf_token": token_b}, follow_redirects=True
    ).data

    # Bob cannot create a budget using Alice's private category
    bad_cat = client.post(
        "/budgets/add",
        data={"csrf_token": token_b, "name": "Sneaky", "category_id": alice_cat_id, "period_month": month, "amount": "500"},
        follow_redirects=True,
    )
    assert b"not found or is not accessible" in bad_cat.data

    # Verify Alice's records are untouched
    with app.app_context():
        db = get_db()
        assert db.execute("SELECT id FROM budgets WHERE id = ?", (alice_budget_id,)).fetchone() is not None
        assert db.execute("SELECT id FROM notifications WHERE id = ?", (alice_notif_id,)).fetchone() is not None


def test_safe_migration_preserves_phase1_data(tmp_path):
    """Simulate an existing Phase 1 SQLite database and verify migration preserves all rows."""
    db_path = tmp_path / "legacy_phase1.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE user_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL UNIQUE,
            currency TEXT NOT NULL DEFAULT 'INR',
            date_format TEXT NOT NULL DEFAULT 'YYYY-MM-DD',
            theme TEXT NOT NULL DEFAULT 'dark',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            color TEXT NOT NULL DEFAULT '#38bdf8',
            is_default INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE UNIQUE INDEX idx_categories_unique_name ON categories (COALESCE(user_id, 0), lower(name), kind);
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            category_id INTEGER,
            type TEXT NOT NULL,
            title TEXT NOT NULL,
            amount REAL NOT NULL,
            category_name TEXT NOT NULL,
            tx_date TEXT NOT NULL,
            payment_method TEXT NOT NULL DEFAULT 'UPI',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO users (full_name, email, password_hash) VALUES ('Legacy User', 'legacy@example.com', 'scrypt:dummy');
        INSERT INTO user_settings (user_id) VALUES (1);
        INSERT INTO transactions (user_id, type, title, amount, category_name, tx_date)
        VALUES (1, 'expense', 'Old Rent', 8000, 'Rent', '2026-11-01');
        """
    )
    conn.commit()
    conn.close()

    # Boot app against legacy DB — migration should run safely on startup
    app1 = create_app("testing", config_overrides={"DATABASE_PATH": str(db_path)})
    with app1.app_context():
        db = get_db()
        tables = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"schema_migrations", "budgets", "notifications"}.issubset(tables)
        assert db.execute("SELECT full_name FROM users WHERE id = 1").fetchone()["full_name"] == "Legacy User"
        assert db.execute("SELECT title FROM transactions WHERE id = 1").fetchone()["title"] == "Old Rent"
        versions = [r["version"] for r in db.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
        assert {1, 2}.issubset(versions)
        expected_versions = versions

    # Running app startup a second time must be idempotent
    app2 = create_app("testing", config_overrides={"DATABASE_PATH": str(db_path)})
    with app2.app_context():
        versions = [r["version"] for r in get_db().execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
        assert versions == expected_versions


def test_notifications_display_ist_while_storing_utc(client, app, auth_helpers):
    auth_helpers["register"](full_name="IST User", email="ist@example.com", password="Password1")

    with app.app_context():
        db = get_db()
        uid = db.execute("SELECT id FROM users WHERE email = 'ist@example.com'").fetchone()["id"]
        db.execute(
            """
            INSERT INTO notifications (user_id, notif_type, title, message, severity, created_at)
            VALUES (?, 'system', 'Afternoon UTC', 'Msg 1', 'info', '2026-12-22 14:18:00')
            """,
            (uid,),
        )
        db.execute(
            """
            INSERT INTO notifications (user_id, notif_type, title, message, severity, created_at)
            VALUES (?, 'system', 'Late Night UTC', 'Msg 2', 'info', '2026-12-22 20:30:00')
            """,
            (uid,),
        )
        db.commit()

    html = client.get("/notifications").data.decode("utf-8")
    # 14:18 UTC -> 07:48 PM IST same day
    assert "2026-12-22 · 07:48 PM IST" in html
    # 20:30 UTC -> 02:00 AM IST next day (midnight rollover handled!)
    assert "2026-12-23 · 02:00 AM IST" in html
    assert "14:18 UTC" not in html
    assert "20:30 UTC" not in html

    # Verify DB still stores UTC unchanged
    with app.app_context():
        db = get_db()
        rows = [
            r["created_at"]
            for r in db.execute("SELECT created_at FROM notifications ORDER BY id").fetchall()
        ]
        assert rows == ["2026-12-22 14:18:00", "2026-12-22 20:30:00"]


def test_budget_alerts_say_category_name_and_overall(client, app, auth_helpers):
    from unittest.mock import patch

    month = _current_month()
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    auth_helpers["register"](full_name="Scope User", email="scope@example.com", password="Password1")
    token = auth_helpers["get_csrf"]()

    # Deliberately pick budget names that DO NOT contain "Food" or "overall"
    client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "Monthly Cap", "category_id": food_id, "period_month": month, "amount": "1000"},
    )
    client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "My Limit", "category_id": "", "period_month": month, "amount": "1000"},
    )

    with patch("app.services.budgets.send_user_whatsapp_alert") as mock_wa:
        _add_tx(client, token, "expense", "Lunch", "850", food_id)

        assert mock_wa.call_count == 2
        wa_labels = [c.kwargs["body_params"][0] for c in mock_wa.call_args_list]
        assert any("Food" in lbl for lbl in wa_labels)
        assert any("overall" in lbl.lower() for lbl in wa_labels)

    notif_html = client.get("/notifications").data.decode("utf-8")
    assert "Food category budget" in notif_html
    assert "overall monthly budget" in notif_html
