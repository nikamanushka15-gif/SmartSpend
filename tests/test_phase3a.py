"""Tests for Phase 3A: Recurring Expenses, Split Expenses, Math, Isolation, and Migration."""

from datetime import date, timedelta
import sqlite3

from app import create_app
from app.db import get_db
from app.services.recurring import advance_due_date, process_due_recurring
from app.services.splits import compute_equal_shares


def test_advance_due_date_month_end_and_leap_year():
    assert advance_due_date("2026-12-01", "daily", 1) == "2026-12-02"
    assert advance_due_date("2026-12-01", "weekly", 1) == "2026-12-08"

    # Monthly preserves anchor_day=31 across Feb & Apr
    assert advance_due_date("2026-01-31", "monthly", 31) == "2026-02-28"
    assert advance_due_date("2026-02-28", "monthly", 31) == "2026-03-31"
    assert advance_due_date("2026-03-31", "monthly", 31) == "2026-04-30"
    assert advance_due_date("2026-04-30", "monthly", 31) == "2026-05-31"

    # Yearly preserves leap day Feb 29
    assert advance_due_date("2024-02-29", "yearly", 29, 2) == "2025-02-28"
    assert advance_due_date("2027-02-28", "yearly", 29, 2) == "2028-02-29"


def test_recurring_lifecycle_and_no_duplicate_occurrences(client, app, auth_helpers):
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/recurring")
    bills_id = auth_helpers["get_category_id"]("Bills", "expense")
    today = date.today()
    two_days_ago = (today - timedelta(days=2)).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()

    # 1. Create daily schedule starting 2 days ago (expects 3 occurrences: -2, -1, today)
    res = client.post(
        "/recurring/add",
        data={
            "csrf_token": token,
            "title": "Daily Coffee Plan",
            "amount": "100",
            "frequency": "daily",
            "category_id": bills_id,
            "payment_method": "UPI",
            "start_date": two_days_ago,
            "reminder_days_before": "2",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Daily Coffee Plan" in res.data

    with app.app_context():
        db = get_db()
        rec_id = db.execute("SELECT id FROM recurring_expenses WHERE title = 'Daily Coffee Plan'").fetchone()["id"]
        occ_count_1 = db.execute("SELECT COUNT(*) AS c FROM recurring_occurrences WHERE recurring_id = ?", (rec_id,)).fetchone()["c"]
        tx_count_1 = db.execute("SELECT COUNT(*) AS c FROM transactions WHERE title = 'Daily Coffee Plan'").fetchone()["c"]
        assert occ_count_1 == 3
        assert tx_count_1 == 3

        # Re-run processing AND even rewind next_due_date backwards to force a duplicate attempt
        db.execute("UPDATE recurring_expenses SET next_due_date = ? WHERE id = ?", (two_days_ago, rec_id))
        db.commit()
        stats = process_due_recurring(db, 1)
        assert stats["generated"] == 0  # ZERO duplicates created!
        assert db.execute("SELECT COUNT(*) AS c FROM transactions WHERE title = 'Daily Coffee Plan'").fetchone()["c"] == 3

        # Upcoming reminder emitted once (due tomorrow, reminder_days_before=2)
        rem_count = db.execute("SELECT COUNT(*) AS c FROM notifications WHERE notif_type = 'system'").fetchone()["c"]
        assert rem_count == 1
        process_due_recurring(db, 1)
        assert db.execute("SELECT COUNT(*) AS c FROM notifications WHERE notif_type = 'system'").fetchone()["c"] == 1

    # 2. Pause schedule & ensure it does not generate due entries
    client.post(f"/recurring/{rec_id}/status", data={"csrf_token": token, "status": "paused"}, follow_redirects=True)
    with app.app_context():
        db = get_db()
        db.execute("UPDATE recurring_expenses SET next_due_date = ? WHERE id = ?", (date.today().isoformat(), rec_id))
        db.commit()
        assert process_due_recurring(db, 1)["generated"] == 0

    # 3. Cancel & edit API check
    client.post(f"/recurring/{rec_id}/status", data={"csrf_token": token, "status": "cancelled"}, follow_redirects=True)
    api = client.get(f"/api/recurring/{rec_id}").get_json()
    assert api["status"] == "cancelled"

    # 4. Delete schedule preserves generated transactions
    client.post(f"/recurring/{rec_id}/delete", data={"csrf_token": token}, follow_redirects=True)
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) AS c FROM transactions WHERE title = 'Daily Coffee Plan'").fetchone()["c"] == 3

    # 5. Future schedule creates reminder when within window
    client.post(
        "/recurring/add",
        data={
            "csrf_token": token,
            "title": "WiFi Bill",
            "amount": "799",
            "frequency": "monthly",
            "category_id": bills_id,
            "payment_method": "Net Banking",
            "start_date": tomorrow,
            "reminder_days_before": "3",
        },
        follow_redirects=True,
    )
    assert b"Upcoming Recurring Expense: WiFi Bill" in client.get("/notifications").data


def test_split_expenses_equal_custom_balances_and_settlements(client, app, auth_helpers):
    # Exact paise math on 100 / 3
    eq = compute_equal_shares(100.00, [1, 2, 3])
    assert [amt for _, amt in eq] == [33.34, 33.33, 33.33]
    assert round(sum(amt for _, amt in eq), 2) == 100.00

    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/splits")
    today = date.today().isoformat()

    # Create group with 3 initial participants
    res = client.post(
        "/splits/groups/add",
        data={
            "csrf_token": token,
            "name": "Flat 302",
            "description": "Shared bills",
            "initial_members": "Aarav, Riya, Kabir",
        },
        follow_redirects=True,
    )
    assert b"Flat 302" in res.data

    with app.app_context():
        db = get_db()
        gid = db.execute("SELECT id FROM expense_groups WHERE name = 'Flat 302'").fetchone()["id"]
        members = {r["name"]: r["id"] for r in db.execute("SELECT id, name FROM group_members WHERE group_id = ?", (gid,)).fetchall()}

    # Add equal expense: Aarav pays 300 split among all 3 -> Riya owes 100, Kabir owes 100
    client.post(
        f"/splits/groups/{gid}/expenses/add",
        data={
            "csrf_token": token,
            "title": "Groceries",
            "amount": "300",
            "expense_date": today,
            "paid_by_member_id": members["Aarav"],
            "split_type": "equal",
            "equal_members": [members["Aarav"], members["Riya"], members["Kabir"]],
        },
        follow_redirects=True,
    )

    # Custom share validation MUST reject mismatch (sum 95 vs total 100)
    bad = client.post(
        f"/splits/groups/{gid}/expenses/add",
        data={
            "csrf_token": token,
            "title": "Bad Pizza",
            "amount": "100",
            "expense_date": today,
            "paid_by_member_id": members["Riya"],
            "split_type": "custom",
            f"custom_share_{members['Aarav']}": "50",
            f"custom_share_{members['Riya']}": "45",
        },
        follow_redirects=True,
    )
    assert b"5.00 less than the total" in bad.data

    # Valid custom expense: Riya pays 100 (Aarav: 60, Riya: 40)
    ok_custom = client.post(
        f"/splits/groups/{gid}/expenses/add",
        data={
            "csrf_token": token,
            "title": "Dinner",
            "amount": "100",
            "expense_date": today,
            "paid_by_member_id": members["Riya"],
            "split_type": "custom",
            f"custom_share_{members['Aarav']}": "60",
            f"custom_share_{members['Riya']}": "40",
        },
        follow_redirects=True,
    )
    assert b"Dinner" in ok_custom.data

    # Net balances:
    # Aarav: paid 300, owed 100+60=160 -> +140
    # Riya:  paid 100, owed 100+40=140 -> -40
    # Kabir: paid 0,   owed 100        -> -100
    detail = client.get(f"/splits/groups/{gid}").data.decode("utf-8")
    assert "140.00" in detail
    assert "40.00" in detail
    assert "100.00" in detail

    # Pending settlement MUST NOT adjust balances yet
    client.post(
        f"/splits/groups/{gid}/settlements/add",
        data={
            "csrf_token": token,
            "from_member_id": members["Kabir"],
            "to_member_id": members["Aarav"],
            "amount": "100",
            "settlement_date": today,
            # is_settled omitted -> pending
        },
        follow_redirects=True,
    )
    assert b"Pending" in client.get(f"/splits/groups/{gid}").data

    # Toggle settlement to settled -> Kabir becomes settled!
    with app.app_context():
        sid = get_db().execute("SELECT id FROM settlements").fetchone()["id"]
    client.post(f"/splits/groups/{gid}/settlements/{sid}/toggle", data={"csrf_token": token}, follow_redirects=True)

    # Settle Riya -> Aarav 40 immediately -> ALL SETTLED UP!
    final_page = client.post(
        f"/splits/groups/{gid}/settlements/add",
        data={
            "csrf_token": token,
            "from_member_id": members["Riya"],
            "to_member_id": members["Aarav"],
            "amount": "40",
            "settlement_date": today,
            "is_settled": "on",
        },
        follow_redirects=True,
    )
    assert b"All settled up" in final_page.data

    # Cannot remove member referenced in expenses
    block_rm = client.post(
        f"/splits/groups/{gid}/members/{members['Aarav']}/delete",
        data={"csrf_token": token},
        follow_redirects=True,
    )
    assert b"Cannot remove" in block_rm.data

    # Safe group deletion clears dependent rows cleanly despite RESTRICT FKs
    client.post(f"/splits/groups/{gid}/delete", data={"csrf_token": token}, follow_redirects=True)
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) AS c FROM expense_groups").fetchone()["c"] == 0
        assert get_db().execute("SELECT COUNT(*) AS c FROM group_members").fetchone()["c"] == 0
        assert get_db().execute("SELECT COUNT(*) AS c FROM split_expenses").fetchone()["c"] == 0


def test_phase3a_cross_user_isolation(client, app, auth_helpers):
    bills_id = auth_helpers["get_category_id"]("Bills", "expense")
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    auth_helpers["register"](full_name="Alice", email="alice3a@example.com", password="Password1")
    token_a = auth_helpers["get_csrf"]()
    client.post(
        "/recurring/add",
        data={
            "csrf_token": token_a,
            "title": "Alice Rent",
            "amount": "12000",
            "frequency": "monthly",
            "category_id": bills_id,
            "payment_method": "Bank Transfer",
            "start_date": tomorrow,
            "reminder_days_before": "2",
        },
    )
    client.post(
        "/splits/groups/add",
        data={"csrf_token": token_a, "name": "Alice Trip", "initial_members": "Alice, Sam"},
    )
    with app.app_context():
        db = get_db()
        alice_rec = db.execute("SELECT id FROM recurring_expenses WHERE title = 'Alice Rent'").fetchone()["id"]
        alice_grp = db.execute("SELECT id FROM expense_groups WHERE name = 'Alice Trip'").fetchone()["id"]
    auth_helpers["logout"]()

    auth_helpers["register"](full_name="Bob", email="bob3a@example.com", password="Password1")
    token_b = auth_helpers["get_csrf"]()

    assert b"Alice Rent" not in client.get("/recurring").data
    assert client.get(f"/api/recurring/{alice_rec}").status_code == 404
    assert b"not found" in client.post(
        f"/recurring/{alice_rec}/delete", data={"csrf_token": token_b}, follow_redirects=True
    ).data

    assert b"Alice Trip" not in client.get("/splits").data
    assert b"Group not found" in client.get(f"/splits/groups/{alice_grp}", follow_redirects=True).data
    assert b"Group not found" in client.post(
        f"/splits/groups/{alice_grp}/delete", data={"csrf_token": token_b}, follow_redirects=True
    ).data


def test_safe_migration_v4_preserves_phase2b_data(tmp_path):
    """Simulate a Phase 2B database and verify migration v4 preserves all existing rows."""
    db_path = tmp_path / "phase2b.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT DEFAULT (datetime('now')));
        INSERT INTO schema_migrations (version, name) VALUES (1, 'initial_phase1_schema'), (2, 'phase2a_budgets_and_notifications'), (3, 'phase2b_savings_goals');
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE user_settings (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL UNIQUE, currency TEXT DEFAULT 'INR', date_format TEXT DEFAULT 'YYYY-MM-DD', theme TEXT DEFAULT 'dark', created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE categories (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT NOT NULL, kind TEXT NOT NULL, color TEXT DEFAULT '#38bdf8', is_default INTEGER DEFAULT 0, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE UNIQUE INDEX idx_categories_unique_name ON categories (COALESCE(user_id, 0), lower(name), kind);
        CREATE TABLE transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, category_id INTEGER, type TEXT NOT NULL, title TEXT NOT NULL, amount REAL NOT NULL, category_name TEXT NOT NULL, tx_date TEXT NOT NULL, payment_method TEXT DEFAULT 'UPI', notes TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE budgets (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, category_id INTEGER, name TEXT NOT NULL, period_month TEXT NOT NULL, amount REAL NOT NULL, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, budget_id INTEGER, notif_type TEXT NOT NULL, title TEXT NOT NULL, message TEXT NOT NULL, severity TEXT DEFAULT 'info', period_month TEXT, dedup_key TEXT, is_read INTEGER DEFAULT 0, created_at TEXT DEFAULT (datetime('now')), read_at TEXT);
        CREATE TABLE savings_goals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, name TEXT NOT NULL, target_amount REAL NOT NULL, target_date TEXT, notes TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE savings_contributions (id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER NOT NULL, user_id INTEGER NOT NULL, amount REAL NOT NULL, contribution_date TEXT NOT NULL, note TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')));
        INSERT INTO users (full_name, email, password_hash) VALUES ('Keep User', 'keep3a@example.com', 'scrypt:x');
        INSERT INTO user_settings (user_id) VALUES (1);
        INSERT INTO savings_goals (user_id, name, target_amount) VALUES (1, 'Keep Goal', 10000);
        """
    )
    conn.commit()
    conn.close()

    app = create_app("testing", config_overrides={"DATABASE_PATH": str(db_path)})
    with app.app_context():
        db = get_db()
        tables = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {
            "recurring_expenses",
            "recurring_occurrences",
            "expense_groups",
            "group_members",
            "split_expenses",
            "expense_shares",
            "settlements",
        }.issubset(tables)
        assert db.execute("SELECT name FROM savings_goals WHERE id = 1").fetchone()["name"] == "Keep Goal"
        versions = [r["version"] for r in db.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
        assert {1, 2, 3, 4}.issubset(versions)
