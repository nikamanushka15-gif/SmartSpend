"""Isolated per-visitor Demo Account creation, realistic sample seeding, and cleanup."""

from collections import deque
from datetime import date, datetime, timedelta, timezone
import secrets
import threading
import time

from werkzeug.security import generate_password_hash

from app.constants import DEFAULT_CURRENCY
from app.services.budgets import sync_budget_notifications


class _DemoRateLimiter:
    """Thread-safe IP rate limiter to prevent demo-account flooding."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = {}

    def check(self, key: str, limit: int = 10, window_seconds: int = 60) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._events.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(window_seconds - (now - dq[0])) + 1)
                return False, retry_after
            dq.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


demo_rate_limiter = _DemoRateLimiter()


def is_demo_user(user) -> bool:
    """Return True when the given user row represents an isolated demo account."""
    if user is None:
        return False
    try:
        return bool(user["is_demo"])
    except (KeyError, IndexError, TypeError):
        return False


def _month_date(ref: date, months_ago: int, day: int) -> str:
    """Return a valid ISO date `months_ago` before `ref`, clamped safely to month end."""
    year = ref.year
    month = ref.month - months_ago
    while month <= 0:
        month += 12
        year -= 1
    # Clamp day to 28 so every month (including Feb) is always valid
    safe_day = max(1, min(day, 28))
    return date(year, month, safe_day).isoformat()


def _cat_map(db) -> dict[tuple[str, str], int]:
    """Return {(kind, name): id} for global default categories."""
    rows = db.execute(
        "SELECT id, kind, name FROM categories WHERE is_default = 1 AND user_id IS NULL"
    ).fetchall()
    return {(r["kind"], r["name"]): int(r["id"]) for r in rows}


def create_isolated_demo_account(db, today: date | None = None) -> dict:
    """
    Create a brand-new, isolated demo user populated with realistic Indian student /
    young-professional sample data across 3 months. Email, WhatsApp, and paid APIs
    are strictly disabled for any account with is_demo = 1.
    """
    ref = today or date.today()
    email = f"demo-{secrets.token_hex(6)}@demo.smartspend.local"
    random_pw = generate_password_hash(secrets.token_urlsafe(32))

    cursor = db.execute(
        """
        INSERT INTO users (full_name, email, password_hash, is_demo)
        VALUES ('Demo Explorer', ?, ?, 1)
        """,
        (email, random_pw),
    )
    user_id = cursor.lastrowid

    db.execute(
        """
        INSERT INTO user_settings (user_id, currency, date_format, theme)
        VALUES (?, ?, 'YYYY-MM-DD', 'dark')
        """,
        (user_id, DEFAULT_CURRENCY),
    )

    cats = _cat_map(db)

    def _add_tx(tx_type: str, title: str, amount: float, cat_name: str, tx_date: str, method: str, note: str = ""):
        cat_id = cats.get((tx_type, cat_name))
        db.execute(
            """
            INSERT INTO transactions
                (user_id, category_id, type, title, amount, category_name, tx_date, payment_method, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, cat_id, tx_type, title, amount, cat_name, tx_date, method, note),
        )

    # Current month sample data (kept <= today so calendar/recent lists feel realistic)
    cur_ym = ref.strftime("%Y-%m")
    today_iso = ref.isoformat()
    earlier_1 = (ref - timedelta(days=min(2, ref.day - 1))).isoformat()
    earlier_2 = (ref - timedelta(days=min(5, ref.day - 1))).isoformat()
    earlier_3 = (ref - timedelta(days=min(7, ref.day - 1))).isoformat()
    month_start = ref.replace(day=1).isoformat()

    _add_tx("income", "Monthly Stipend", 28000, "Salary", month_start, "Bank Transfer", "Sample income")
    _add_tx("income", "UI Freelance Project", 6500, "Freelancing", earlier_2, "UPI", "Sample freelance payment")
    _add_tx("expense", "PG Room Rent", 9500, "Rent", month_start, "Bank Transfer", "Sample monthly rent")
    _add_tx("expense", "Grocery Run & Veggies", 2450, "Food", earlier_2, "UPI", "Sample groceries")
    _add_tx("expense", "College Cafe & Lunch", 1180, "Food", earlier_1, "UPI", "Sample meals")
    _add_tx("expense", "Metro & Bus Pass", 950, "Transportation", earlier_3, "UPI", "Sample commute")
    _add_tx("expense", "Online Course Renewal", 1499, "Education", earlier_2, "Debit Card", "Sample course")
    _add_tx("expense", "Electricity & Wi-Fi", 1250, "Bills", earlier_1, "UPI", "Sample utilities")
    _add_tx("expense", "Running Shoes", 2800, "Shopping", today_iso, "Credit Card", "Sample purchase")
    _add_tx("expense", "Movie Night", 620, "Entertainment", today_iso, "UPI", "Sample outing")

    # Previous month (enables real month-over-month comparison & trends)
    _add_tx("income", "Monthly Stipend", 28000, "Salary", _month_date(ref, 1, 1), "Bank Transfer")
    _add_tx("income", "Tutoring Bonus", 3000, "Pocket Money", _month_date(ref, 1, 14), "Cash")
    _add_tx("expense", "PG Room Rent", 9500, "Rent", _month_date(ref, 1, 1), "Bank Transfer")
    _add_tx("expense", "Groceries & Mess", 4100, "Food", _month_date(ref, 1, 12), "UPI")
    _add_tx("expense", "Metro & Auto", 1350, "Transportation", _month_date(ref, 1, 16), "UPI")
    _add_tx("expense", "Streaming Bundle", 649, "Subscriptions", _month_date(ref, 1, 18), "Credit Card")
    _add_tx("expense", "Books & Stationery", 1200, "Education", _month_date(ref, 1, 20), "UPI")
    _add_tx("expense", "Pharmacy Visit", 580, "Healthcare", _month_date(ref, 1, 22), "Cash")

    # Two months ago (richer 3-6 month Analytics charts)
    _add_tx("income", "Monthly Stipend", 26000, "Salary", _month_date(ref, 2, 1), "Bank Transfer")
    _add_tx("expense", "PG Room Rent", 9500, "Rent", _month_date(ref, 2, 1), "Bank Transfer")
    _add_tx("expense", "Food & Groceries", 3850, "Food", _month_date(ref, 2, 11), "UPI")
    _add_tx("expense", "Commute Pass", 1100, "Transportation", _month_date(ref, 2, 15), "UPI")
    _add_tx("expense", "Jacket Purchase", 2200, "Shopping", _month_date(ref, 2, 20), "Debit Card")

    # Budgets (overall + Food >= 80% warning + Shopping)
    food_cat_id = cats.get(("expense", "Food"))
    shop_cat_id = cats.get(("expense", "Shopping"))
    db.execute(
        "INSERT INTO budgets (user_id, category_id, name, period_month, amount) VALUES (?, NULL, 'Monthly Overall Budget', ?, 25000)",
        (user_id, cur_ym),
    )
    db.execute(
        "INSERT INTO budgets (user_id, category_id, name, period_month, amount) VALUES (?, ?, 'Food Budget', ?, 4000)",
        (user_id, food_cat_id, cur_ym),
    )
    db.execute(
        "INSERT INTO budgets (user_id, category_id, name, period_month, amount) VALUES (?, ?, 'Shopping Limit', ?, 3000)",
        (user_id, shop_cat_id, cur_ym),
    )

    # Savings Goals + Contributions
    db.execute(
        """
        INSERT INTO savings_goals (user_id, name, target_amount, target_date, notes)
        VALUES (?, 'Emergency Fund', 50000, ?, 'Sample 3-month cushion')
        """,
        (user_id, (ref + timedelta(days=180)).isoformat()),
    )
    db.execute(
        """
        INSERT INTO savings_goals (user_id, name, target_amount, target_date, notes)
        VALUES (?, 'New Laptop', 65000, ?, 'Sample study laptop goal')
        """,
        (user_id, (ref + timedelta(days=270)).isoformat()),
    )
    goal_rows = db.execute("SELECT id, name FROM savings_goals WHERE user_id = ? ORDER BY id", (user_id,)).fetchall()
    if len(goal_rows) >= 2:
        db.execute(
            "INSERT INTO savings_contributions (goal_id, user_id, amount, contribution_date, note) VALUES (?, ?, 12000, ?, 'Opening sample saving')",
            (goal_rows[0]["id"], user_id, _month_date(ref, 1, 25)),
        )
        db.execute(
            "INSERT INTO savings_contributions (goal_id, user_id, amount, contribution_date, note) VALUES (?, ?, 6500, ?, 'Monthly transfer')",
            (goal_rows[0]["id"], user_id, earlier_1),
        )
        db.execute(
            "INSERT INTO savings_contributions (goal_id, user_id, amount, contribution_date, note) VALUES (?, ?, 15000, ?, 'Freelance bonus')",
            (goal_rows[1]["id"], user_id, earlier_2),
        )

    # Recurring Expenses (upcoming schedules)
    next_rent = (ref + timedelta(days=8)).isoformat()
    next_sub = (ref + timedelta(days=2)).isoformat()
    rent_cat = cats.get(("expense", "Rent"))
    sub_cat = cats.get(("expense", "Subscriptions"))
    db.execute(
        """
        INSERT INTO recurring_expenses
            (user_id, category_id, title, amount, category_name, payment_method,
             frequency, start_date, next_due_date, anchor_day, reminder_days_before, status, notes)
        VALUES (?, ?, 'PG Room Rent', 9500, 'Rent', 'Bank Transfer', 'monthly', ?, ?, ?, 3, 'active', 'Sample recurring rent')
        """,
        (user_id, rent_cat, month_start, next_rent, min(28, ref.day)),
    )
    db.execute(
        """
        INSERT INTO recurring_expenses
            (user_id, category_id, title, amount, category_name, payment_method,
             frequency, start_date, next_due_date, anchor_day, reminder_days_before, status, notes)
        VALUES (?, ?, 'Music & Cloud Plan', 299, 'Subscriptions', 'UPI', 'monthly', ?, ?, ?, 2, 'active', 'Sample subscription')
        """,
        (user_id, sub_cat, month_start, next_sub, min(28, (ref + timedelta(days=2)).day)),
    )

    # Split Expense Group with 3 members, 2 shared expenses & 1 pending settlement
    grp_cur = db.execute(
        """
        INSERT INTO expense_groups (user_id, name, description)
        VALUES (?, 'Weekend Trip', 'Sample shared trip expenses')
        """,
        (user_id,),
    )
    group_id = grp_cur.lastrowid
    for member_name in ("You", "Aarav", "Sneha"):
        db.execute(
            "INSERT INTO group_members (group_id, user_id, name) VALUES (?, ?, ?)",
            (group_id, user_id, member_name),
        )
    members = {
        r["name"]: int(r["id"])
        for r in db.execute("SELECT id, name FROM group_members WHERE group_id = ?", (group_id,)).fetchall()
    }
    se_cur = db.execute(
        """
        INSERT INTO split_expenses (group_id, user_id, paid_by_member_id, title, amount, split_type, expense_date, notes)
        VALUES (?, ?, ?, 'Hotel Stay', 4500, 'equal', ?, 'Split equally')
        """,
        (group_id, user_id, members["You"], earlier_3),
    )
    se_id = se_cur.lastrowid
    for m_id in members.values():
        db.execute(
            "INSERT INTO expense_shares (split_expense_id, member_id, share_amount) VALUES (?, ?, 1500)",
            (se_id, m_id),
        )
    db.execute(
        """
        INSERT INTO settlements (group_id, user_id, from_member_id, to_member_id, amount, settlement_date, note, is_settled)
        VALUES (?, ?, ?, ?, 500, ?, 'Partial advance', 1)
        """,
        (group_id, user_id, members["Aarav"], members["You"], earlier_2),
    )

    db.commit()

    # Emit real deduplicated in-app budget notifications (WhatsApp is strictly skipped for demo accounts)
    sync_budget_notifications(db, user_id, period_month=cur_ym)

    return {"id": user_id, "email": email, "full_name": "Demo Explorer"}


def cleanup_stale_demo_accounts(db, max_age_hours: int = 24) -> int:
    """Delete demo accounts older than max_age_hours (ON DELETE CASCADE removes all sample rows)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=max(1, int(max_age_hours)))).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    cursor = db.execute(
        "DELETE FROM users WHERE is_demo = 1 AND created_at < ?",
        (cutoff,),
    )
    db.commit()
    return cursor.rowcount
