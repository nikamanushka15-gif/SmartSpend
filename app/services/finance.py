"""Reusable financial calculations and queries scoped to a single user."""

from datetime import date
from decimal import Decimal
import sqlite3


def _to_money(value) -> float:
    """Safely convert a SQL numeric result to a 2-decimal float."""
    if value is None:
        return 0.0
    return float(round(Decimal(str(value)), 2))


def _month_bounds(ref_date: date | None = None) -> tuple[str, str, str]:
    """Return (month_start, next_month_start, month_label) for the given date."""
    today = ref_date or date.today()
    start = today.replace(day=1)
    if start.month == 12:
        next_start = date(start.year + 1, 1, 1)
    else:
        next_start = date(start.year, start.month + 1, 1)
    return start.isoformat(), next_start.isoformat(), start.strftime("%B %Y")


def _last_n_months(n: int = 6, ref_date: date | None = None) -> list[dict]:
    """Return the last n calendar months in chronological order."""
    today = ref_date or date.today()
    year = today.year
    month = today.month
    months = []
    for _ in range(n):
        start = date(year, month, 1)
        if month == 12:
            end = date(year + 1, 1, 1)
        else:
            end = date(year, month + 1, 1)
        months.append(
            {
                "key": start.strftime("%Y-%m"),
                "label": start.strftime("%b %Y"),
                "short_label": start.strftime("%b"),
                "start": start.isoformat(),
                "end": end.isoformat(),
            }
        )
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    months.reverse()
    return months


def get_user_categories(db: sqlite3.Connection, user_id: int, kind: str | None = None) -> list[sqlite3.Row]:
    """Return global default categories plus this user's custom categories."""
    if kind in ("expense", "income"):
        return db.execute(
            """
            SELECT id, user_id, name, kind, color, is_default
            FROM categories
            WHERE kind = ? AND (user_id IS NULL OR user_id = ?)
            ORDER BY is_default DESC, lower(name) ASC
            """,
            (kind, user_id),
        ).fetchall()

    return db.execute(
        """
        SELECT id, user_id, name, kind, color, is_default
        FROM categories
        WHERE user_id IS NULL OR user_id = ?
        ORDER BY kind ASC, is_default DESC, lower(name) ASC
        """,
        (user_id,),
    ).fetchall()


def get_dashboard_summary(db: sqlite3.Connection, user_id: int, ref_date: date | None = None) -> dict:
    """Compute core dashboard totals strictly from the user's database records."""
    today = ref_date or date.today()
    month_start, next_month_start, month_label = _month_bounds(today)

    # All-time totals
    row_all = db.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0) AS total_income,
            COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS total_expenses,
            COUNT(*) AS tx_count
        FROM transactions
        WHERE user_id = ?
        """,
        (user_id,),
    ).fetchone()

    # Current month totals
    row_month = db.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0) AS month_income,
            COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS month_expenses,
            COUNT(*) AS month_tx_count
        FROM transactions
        WHERE user_id = ? AND tx_date >= ? AND tx_date < ?
        """,
        (user_id, month_start, next_month_start),
    ).fetchone()

    # Previous month totals (for real delta comparison)
    prev_ref = date(today.year - 1, 12, 1) if today.month == 1 else date(today.year, today.month - 1, 1)
    prev_start, prev_end, prev_label = _month_bounds(prev_ref)
    row_prev = db.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0) AS prev_income,
            COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS prev_expenses
        FROM transactions
        WHERE user_id = ? AND tx_date >= ? AND tx_date < ?
        """,
        (user_id, prev_start, prev_end),
    ).fetchone()

    total_income = _to_money(row_all["total_income"])
    total_expenses = _to_money(row_all["total_expenses"])
    total_balance = _to_money(Decimal(str(total_income)) - Decimal(str(total_expenses)))

    month_income = _to_money(row_month["month_income"])
    month_expenses = _to_money(row_month["month_expenses"])
    month_savings = _to_money(Decimal(str(month_income)) - Decimal(str(month_expenses)))

    prev_income = _to_money(row_prev["prev_income"])
    prev_expenses = _to_money(row_prev["prev_expenses"])

    savings_rate = None
    if month_income > 0:
        savings_rate = round((month_savings / month_income) * 100, 1)

    return {
        "total_balance": total_balance,
        "total_income": total_income,
        "total_expenses": total_expenses,
        "tx_count": int(row_all["tx_count"] or 0),
        "month_label": month_label,
        "month_income": month_income,
        "month_expenses": month_expenses,
        "month_savings": month_savings,
        "month_tx_count": int(row_month["month_tx_count"] or 0),
        "prev_label": prev_label,
        "prev_income": prev_income,
        "prev_expenses": prev_expenses,
        "savings_rate": savings_rate,
    }


def get_monthly_series(db: sqlite3.Connection, user_id: int, months: int = 6, ref_date: date | None = None) -> dict:
    """Return chronological monthly income, expenses, and net savings series."""
    buckets = _last_n_months(months, ref_date)
    start_date = buckets[0]["start"]
    end_date = buckets[-1]["end"]

    rows = db.execute(
        """
        SELECT
            substr(tx_date, 1, 7) AS ym,
            COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0) AS income,
            COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS expenses
        FROM transactions
        WHERE user_id = ? AND tx_date >= ? AND tx_date < ?
        GROUP BY substr(tx_date, 1, 7)
        """,
        (user_id, start_date, end_date),
    ).fetchall()

    lookup = {r["ym"]: (_to_money(r["income"]), _to_money(r["expenses"])) for r in rows}

    labels = []
    income_data = []
    expense_data = []
    savings_data = []
    has_data = False

    for b in buckets:
        inc, exp = lookup.get(b["key"], (0.0, 0.0))
        if inc > 0 or exp > 0:
            has_data = True
        labels.append(b["short_label"])
        income_data.append(inc)
        expense_data.append(exp)
        savings_data.append(_to_money(Decimal(str(inc)) - Decimal(str(exp))))

    return {
        "labels": labels,
        "full_labels": [b["label"] for b in buckets],
        "income": income_data,
        "expenses": expense_data,
        "savings": savings_data,
        "has_data": has_data,
    }


def get_expense_category_breakdown(
    db: sqlite3.Connection,
    user_id: int,
    scope: str = "month",
    ref_date: date | None = None,
) -> list[dict]:
    """Return expense totals grouped by category for either current month or all time."""
    if scope == "all":
        rows = db.execute(
            """
            SELECT
                t.category_name AS name,
                COALESCE(MAX(c.color), '#94a3b8') AS color,
                SUM(t.amount) AS total,
                COUNT(*) AS count
            FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.user_id = ? AND t.type = 'expense'
            GROUP BY t.category_name
            ORDER BY total DESC
            """,
            (user_id,),
        ).fetchall()
    else:
        month_start, next_month_start, _ = _month_bounds(ref_date)
        rows = db.execute(
            """
            SELECT
                t.category_name AS name,
                COALESCE(MAX(c.color), '#94a3b8') AS color,
                SUM(t.amount) AS total,
                COUNT(*) AS count
            FROM transactions t
            LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.user_id = ? AND t.type = 'expense'
              AND t.tx_date >= ? AND t.tx_date < ?
            GROUP BY t.category_name
            ORDER BY total DESC
            """,
            (user_id, month_start, next_month_start),
        ).fetchall()

    grand_total = sum((_to_money(r["total"]) for r in rows), 0.0)
    breakdown = []
    for r in rows:
        total = _to_money(r["total"])
        pct = round((total / grand_total) * 100, 1) if grand_total > 0 else 0.0
        breakdown.append(
            {
                "name": r["name"],
                "color": r["color"],
                "total": total,
                "count": int(r["count"]),
                "percentage": pct,
            }
        )
    return breakdown


def get_recent_transactions(db: sqlite3.Connection, user_id: int, limit: int = 8) -> list[sqlite3.Row]:
    """Fetch the most recent transactions belonging to the user."""
    return db.execute(
        """
        SELECT
            t.id, t.type, t.title, t.amount, t.category_id, t.category_name,
            t.tx_date, t.payment_method, t.notes,
            COALESCE(c.color, '#94a3b8') AS category_color
        FROM transactions t
        LEFT JOIN categories c ON c.id = t.category_id
        WHERE t.user_id = ?
        ORDER BY t.tx_date DESC, t.id DESC
        LIMIT ?
        """,
        (user_id, limit),
    ).fetchall()


def build_smart_insights(
    summary: dict,
    month_categories: list[dict],
    currency_symbol: str = "₹",
) -> list[dict]:
    """Generate transparent, data-backed insights with explicit fact vs recommendation labels."""
    insights: list[dict] = []

    if summary["tx_count"] == 0:
        return insights

    # Top spending category this month
    if month_categories:
        top = month_categories[0]
        insights.append(
            {
                "kind": "fact",
                "badge": "Calculated Fact",
                "tone": "info",
                "text": (
                    f"{top['name']} is your highest expense category in {summary['month_label']} "
                    f"at {currency_symbol}{top['total']:,.2f} ({top['percentage']}% of monthly spending)."
                ),
            }
        )

    # Month-over-month expense comparison when previous month has data
    if summary["prev_expenses"] > 0 and summary["month_expenses"] > 0:
        diff = _to_money(Decimal(str(summary["month_expenses"])) - Decimal(str(summary["prev_expenses"])))
        pct = round(abs(diff) / summary["prev_expenses"] * 100, 1)
        if diff > 0:
            insights.append(
                {
                    "kind": "fact",
                    "badge": "Calculated Fact",
                    "tone": "warning",
                    "text": (
                        f"Your expenses in {summary['month_label']} are {pct}% higher "
                        f"(+{currency_symbol}{diff:,.2f}) than {summary['prev_label']}."
                    ),
                }
            )
        elif diff < 0:
            insights.append(
                {
                    "kind": "fact",
                    "badge": "Calculated Fact",
                    "tone": "positive",
                    "text": (
                        f"Your expenses in {summary['month_label']} are {pct}% lower "
                        f"(-{currency_symbol}{abs(diff):,.2f}) than {summary['prev_label']}."
                    ),
                }
            )

    # Monthly savings rate observation
    if summary["month_income"] > 0:
        rate = summary["savings_rate"]
        if summary["month_savings"] < 0:
            insights.append(
                {
                    "kind": "recommendation",
                    "badge": "Suggestion",
                    "tone": "danger",
                    "text": (
                        f"You spent {currency_symbol}{abs(summary['month_savings']):,.2f} more than you earned "
                        f"in {summary['month_label']}. Consider reviewing your top categories to bring spending below income."
                    ),
                }
            )
        elif rate is not None and rate >= 20:
            insights.append(
                {
                    "kind": "fact",
                    "badge": "Calculated Fact",
                    "tone": "positive",
                    "text": (
                        f"You saved {rate}% of your recorded income in {summary['month_label']} "
                        f"({currency_symbol}{summary['month_savings']:,.2f})."
                    ),
                }
            )
        elif rate is not None:
            insights.append(
                {
                    "kind": "recommendation",
                    "badge": "Suggestion",
                    "tone": "info",
                    "text": (
                        f"Your current savings rate for {summary['month_label']} is {rate}%. "
                        "Trimming non-essential purchases could help increase monthly savings."
                    ),
                }
            )
    elif summary["month_expenses"] > 0:
        insights.append(
            {
                "kind": "recommendation",
                "badge": "Suggestion",
                "tone": "info",
                "text": (
                    f"You have recorded {currency_symbol}{summary['month_expenses']:,.2f} in expenses for "
                    f"{summary['month_label']} with no income logged yet this month. Add income to calculate your savings rate."
                ),
            }
        )

    return insights


def query_transactions(
    db: sqlite3.Connection,
    user_id: int,
    tx_type: str | None = None,
    search: str = "",
    category_id: int | None = None,
    payment_method: str = "",
    date_from: str = "",
    date_to: str = "",
    sort: str = "date_desc",
) -> list[sqlite3.Row]:
    """Query user transactions with safe parameterized filters and sorting."""
    clauses = ["t.user_id = ?"]
    params: list = [user_id]

    if tx_type in ("income", "expense"):
        clauses.append("t.type = ?")
        params.append(tx_type)

    if search:
        like_term = f"%{search.strip()}%"
        clauses.append("(t.title LIKE ? OR t.category_name LIKE ? OR t.notes LIKE ?)")
        params.extend([like_term, like_term, like_term])

    if category_id is not None:
        clauses.append("t.category_id = ?")
        params.append(category_id)

    if payment_method:
        clauses.append("t.payment_method = ?")
        params.append(payment_method)

    if date_from:
        clauses.append("t.tx_date >= ?")
        params.append(date_from)

    if date_to:
        clauses.append("t.tx_date <= ?")
        params.append(date_to)

    sort_map = {
        "date_desc": "t.tx_date DESC, t.id DESC",
        "date_asc": "t.tx_date ASC, t.id ASC",
        "amount_desc": "t.amount DESC, t.tx_date DESC",
        "amount_asc": "t.amount ASC, t.tx_date DESC",
        "title_asc": "lower(t.title) ASC, t.tx_date DESC",
    }
    order_by = sort_map.get(sort, sort_map["date_desc"])

    sql = f"""
        SELECT
            t.id, t.type, t.title, t.amount, t.category_id, t.category_name,
            t.tx_date, t.payment_method, t.notes, t.created_at, t.updated_at,
            COALESCE(c.color, '#94a3b8') AS category_color
        FROM transactions t
        LEFT JOIN categories c ON c.id = t.category_id
        WHERE {' AND '.join(clauses)}
        ORDER BY {order_by}
    """
    return db.execute(sql, params).fetchall()
