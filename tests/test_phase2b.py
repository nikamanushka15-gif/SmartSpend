"""Tests for Phase 2B: Savings Goals, Contributions, Analytics, Isolation, and Migration."""

from datetime import date, timedelta
import sqlite3

from app import create_app
from app.db import get_db


def _today():
    return date.today().isoformat()


def _prev_month_date(day=10):
    today = date.today()
    prev = date(today.year - 1, 12, day) if today.month == 1 else date(today.year, today.month - 1, day)
    return prev.isoformat()


def _add_tx(client, token, tx_type, title, amount, category_id, tx_date):
    return client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": tx_type,
            "title": title,
            "amount": str(amount),
            "category_id": category_id,
            "tx_date": tx_date,
            "payment_method": "UPI",
            "next": "/transactions",
        },
        follow_redirects=True,
    )


def test_savings_goals_crud_and_contributions(client, app, auth_helpers):
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/savings")
    today = _today()

    # Empty state
    assert b"No savings goals yet" in client.get("/savings").data

    # Create goal
    res = client.post(
        "/savings/add",
        data={
            "csrf_token": token,
            "name": "Emergency Fund",
            "target_amount": "10000",
            "target_date": "2027-06-30",
            "notes": "6 months buffer",
        },
        follow_redirects=True,
    )
    assert b"Emergency Fund" in res.data
    assert b"10,000.00" in res.data

    with app.app_context():
        goal_id = get_db().execute("SELECT id FROM savings_goals WHERE name = 'Emergency Fund'").fetchone()["id"]

    # Add two contributions (3500.50 + 2499.50 = 6000.00 -> 60.0%, remaining 4000.00)
    client.post(
        f"/savings/{goal_id}/contribute",
        data={"csrf_token": token, "amount": "3500.50", "contribution_date": today, "note": "First"},
        follow_redirects=True,
    )
    res2 = client.post(
        f"/savings/{goal_id}/contribute",
        data={"csrf_token": token, "amount": "2499.50", "contribution_date": today, "note": "Second"},
        follow_redirects=True,
    )
    assert b"6,000.00" in res2.data
    assert b"4,000.00" in res2.data
    assert b"60.0%" in res2.data

    # Dashboard shows real savings goal progress
    dash = client.get("/")
    assert b"Emergency Fund" in dash.data
    assert b"60.0%" in dash.data

    # Add 4000.00 -> 100.0% Goal Reached
    reached = client.post(
        f"/savings/{goal_id}/contribute",
        data={"csrf_token": token, "amount": "4000", "contribution_date": today, "note": "Final"},
        follow_redirects=True,
    )
    assert b"Goal Reached" in reached.data
    assert b"100.0%" in reached.data

    # Edit goal target upwards -> no longer complete
    edited = client.post(
        f"/savings/{goal_id}/edit",
        data={"csrf_token": token, "name": "Safety Net", "target_amount": "20000", "target_date": "2027-12-31"},
        follow_redirects=True,
    )
    assert b"Safety Net" in edited.data
    assert b"50.0%" in edited.data

    # Delete one contribution updates saved total
    with app.app_context():
        contrib_id = get_db().execute("SELECT id FROM savings_contributions WHERE note = 'Final'").fetchone()["id"]
    after_del_c = client.post(f"/savings/contributions/{contrib_id}/delete", data={"csrf_token": token}, follow_redirects=True)
    assert b"6,000.00" in after_del_c.data
    assert b"30.0%" in after_del_c.data

    # Delete goal cascades contributions
    client.post(f"/savings/{goal_id}/delete", data={"csrf_token": token}, follow_redirects=True)
    assert client.get(f"/api/savings/{goal_id}").status_code == 404
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) AS c FROM savings_contributions").fetchone()["c"] == 0


def test_savings_validation_rejects_bad_inputs(client, app, auth_helpers):
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/savings")

    r1 = client.post(
        "/savings/add",
        data={"csrf_token": token, "name": "Bad Goal", "target_amount": "-100"},
        follow_redirects=True,
    )
    assert b"positive number" in r1.data

    r2 = client.post(
        "/savings/add",
        data={"csrf_token": token, "name": "Bad Date", "target_amount": "1000", "target_date": "not-a-date"},
        follow_redirects=True,
    )
    assert b"valid date" in r2.data


def test_analytics_real_data_range_weekly_and_comparison(client, auth_helpers):
    auth_helpers["register"]()
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    travel_id = auth_helpers["get_category_id"]("Travel", "expense")
    token = auth_helpers["get_csrf"]()

    # Empty state first
    empty_html = client.get("/analytics").data
    assert b"No transactions in this date range" in empty_html

    today = date.today()
    cur_d1 = today.replace(day=1).isoformat()
    cur_d2 = today.isoformat()
    prev_d = _prev_month_date(10)
    old_d = "2020-01-15"

    # Previous month: income 8000, expense 2000 (savings 6000)
    _add_tx(client, token, "income", "Prev Salary", "8000", salary_id, prev_d)
    _add_tx(client, token, "expense", "Prev Food", "2000", food_id, prev_d)

    # Current month: income 10000, expense food 3000 + travel 1000 = 4000 (savings 6000)
    _add_tx(client, token, "income", "Cur Salary", "10000", salary_id, cur_d1)
    _add_tx(client, token, "expense", "Cur Food", "3000", food_id, cur_d1)
    _add_tx(client, token, "expense", "Cur Travel", "1000", travel_id, cur_d2)

    # Outside range record
    _add_tx(client, token, "expense", "Ancient Expense", "9999", food_id, old_d)

    # Custom date range: current month only
    api = client.get(f"/api/analytics/data?date_from={cur_d1}&date_to={cur_d2}").get_json()
    assert api["summary"]["total_income"] == 10000.0
    assert api["summary"]["total_expenses"] == 4000.0
    assert api["summary"]["net_savings"] == 6000.0
    assert api["summary"]["savings_rate"] == 60.0
    assert api["summary"]["highest_category"]["name"] == "Food"
    assert api["summary"]["highest_category"]["total"] == 3000.0

    # Category pie excludes Ancient Expense
    assert len(api["categories"]) == 2
    assert api["categories"][0]["name"] == "Food"
    assert api["categories"][0]["percentage"] == 75.0
    assert api["categories"][1]["name"] == "Travel"
    assert api["categories"][1]["percentage"] == 25.0

    # Weekly spending populated
    assert api["weekly"]["has_data"] is True
    assert round(sum(api["weekly"]["values"]), 2) == 4000.0

    # Previous month comparison (10000 vs 8000 = +25%, 4000 vs 2000 = +100%)
    cmp = api["comparison"]
    assert cmp["has_previous_data"] is True
    assert cmp["income_pct"] == 25.0
    assert cmp["expense_pct"] == 100.0
    assert cmp["savings_diff"] == 0.0

    # Swapped dates handled safely
    swapped = client.get(f"/api/analytics/data?date_from={cur_d2}&date_to={cur_d1}").get_json()
    assert swapped["summary"]["total_expenses"] == 4000.0

    # HTML page renders charts & highest category
    html = client.get(f"/analytics?date_from={cur_d1}&date_to={cur_d2}").data
    assert b"anMonthlyIncomeChart" in html
    assert b"anMonthlyExpenseChart" in html
    assert b"anCategoryPieChart" in html
    assert b"anWeeklyChart" in html
    assert b"Food" in html


def test_phase2b_cross_user_isolation(client, app, auth_helpers):
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    today = _today()

    # Alice creates a savings goal, contribution, and expense
    auth_helpers["register"](full_name="Alice", email="alice2b@example.com", password="Password1")
    token_a = auth_helpers["get_csrf"]()
    client.post(
        "/savings/add",
        data={"csrf_token": token_a, "name": "Alice Secret Goal", "target_amount": "50000"},
    )
    with app.app_context():
        alice_goal_id = get_db().execute("SELECT id FROM savings_goals WHERE name = 'Alice Secret Goal'").fetchone()["id"]
    client.post(
        f"/savings/{alice_goal_id}/contribute",
        data={"csrf_token": token_a, "amount": "5000", "contribution_date": today},
    )
    with app.app_context():
        alice_contrib_id = get_db().execute("SELECT id FROM savings_contributions").fetchone()["id"]
    _add_tx(client, token_a, "expense", "Alice Expense", "777", food_id, today)
    auth_helpers["logout"]()

    # Bob logs in
    auth_helpers["register"](full_name="Bob", email="bob2b@example.com", password="Password1")
    token_b = auth_helpers["get_csrf"]()

    # Bob cannot see/edit/delete/contribute to Alice's goal or contribution
    assert b"Alice Secret Goal" not in client.get("/savings").data
    assert client.get(f"/api/savings/{alice_goal_id}").status_code == 404
    assert b"not found" in client.post(
        f"/savings/{alice_goal_id}/contribute",
        data={"csrf_token": token_b, "amount": "100", "contribution_date": today},
        follow_redirects=True,
    ).data
    assert b"not found" in client.post(
        f"/savings/{alice_goal_id}/delete",
        data={"csrf_token": token_b},
        follow_redirects=True,
    ).data
    assert b"not found" in client.post(
        f"/savings/contributions/{alice_contrib_id}/delete",
        data={"csrf_token": token_b},
        follow_redirects=True,
    ).data

    # Bob's analytics exclude Alice's 777 expense
    bob_api = client.get("/api/analytics/data").get_json()
    assert bob_api["summary"]["total_expenses"] == 0.0
    assert bob_api["categories"] == []
    assert bob_api["weekly"]["has_data"] is False


def test_safe_migration_phase2a_to_phase2b_preserves_data(tmp_path):
    """Simulate a Phase 2A database and verify migration v3 preserves all rows."""
    db_path = tmp_path / "phase2a.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT DEFAULT (datetime('now')));
        INSERT INTO schema_migrations (version, name) VALUES (1, 'initial_phase1_schema'), (2, 'phase2a_budgets_and_notifications');
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE user_settings (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL UNIQUE, currency TEXT DEFAULT 'INR', date_format TEXT DEFAULT 'YYYY-MM-DD', theme TEXT DEFAULT 'dark', created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE categories (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT NOT NULL, kind TEXT NOT NULL, color TEXT DEFAULT '#38bdf8', is_default INTEGER DEFAULT 0, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE UNIQUE INDEX idx_categories_unique_name ON categories (COALESCE(user_id, 0), lower(name), kind);
        CREATE TABLE transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, category_id INTEGER, type TEXT NOT NULL, title TEXT NOT NULL, amount REAL NOT NULL, category_name TEXT NOT NULL, tx_date TEXT NOT NULL, payment_method TEXT DEFAULT 'UPI', notes TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE budgets (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, category_id INTEGER, name TEXT NOT NULL, period_month TEXT NOT NULL, amount REAL NOT NULL, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, budget_id INTEGER, notif_type TEXT NOT NULL, title TEXT NOT NULL, message TEXT NOT NULL, severity TEXT DEFAULT 'info', period_month TEXT, dedup_key TEXT, is_read INTEGER DEFAULT 0, created_at TEXT DEFAULT (datetime('now')), read_at TEXT);
        INSERT INTO users (full_name, email, password_hash) VALUES ('Keep Me', 'keep@example.com', 'scrypt:x');
        INSERT INTO user_settings (user_id) VALUES (1);
        INSERT INTO transactions (user_id, type, title, amount, category_name, tx_date) VALUES (1, 'expense', 'Kept Expense', 450, 'Food', '2026-12-01');
        INSERT INTO budgets (user_id, name, period_month, amount) VALUES (1, 'Kept Budget', '2026-12', 2000);
        """
    )
    conn.commit()
    conn.close()

    app = create_app("testing", config_overrides={"DATABASE_PATH": str(db_path)})
    with app.app_context():
        db = get_db()
        tables = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"savings_goals", "savings_contributions"}.issubset(tables)
        assert db.execute("SELECT full_name FROM users WHERE id = 1").fetchone()["full_name"] == "Keep Me"
        assert db.execute("SELECT title FROM transactions WHERE id = 1").fetchone()["title"] == "Kept Expense"
        assert db.execute("SELECT name FROM budgets WHERE id = 1").fetchone()["name"] == "Kept Budget"
        versions = [r["version"] for r in db.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
        assert {1, 2, 3}.issubset(versions)
