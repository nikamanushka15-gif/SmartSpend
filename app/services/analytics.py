"""Analytics aggregations computed strictly from real user database records."""

from datetime import date, datetime, timedelta
from decimal import Decimal
import sqlite3

from app.security import parse_iso_date


def _to_dec(value) -> Decimal:
    return Decimal(str(value or 0))


def _to_money(value) -> float:
    return float(round(_to_dec(value), 2))


def _add_months(dt: date, delta: int) -> date:
    """Shift a date to the first day of the month offset by delta."""
    month_idx = (dt.year * 12 + (dt.month - 1)) + delta
    year, month_zero = divmod(month_idx, 12)
    return date(year, month_zero + 1, 1)


def _month_bounds(ref_date: date) -> tuple[str, str, str]:
    start = ref_date.replace(day=1)
    next_start = _add_months(start, 1)
    return start.isoformat(), next_start.isoformat(), start.strftime("%B %Y")


def _pct_change(current: Decimal, previous: Decimal) -> float | None:
    """Return exact percentage change from previous to current, or None if previous is 0."""
    if previous == 0:
        return None
    return float(round(((current - previous) / abs(previous)) * Decimal("100"), 1))


def resolve_date_range(
    db: sqlite3.Connection,
    user_id: int,
    raw_from: str = "",
    raw_to: str = "",
    preset: str = "",
    ref_date: date | None = None,
) -> dict:
    """Resolve a validated date range from explicit inputs or named presets."""
    today = ref_date or date.today()
    date_from = parse_iso_date(raw_from) or ""
    date_to = parse_iso_date(raw_to) or ""
    active_preset = preset.strip().lower()

    if date_from or date_to:
        active_preset = "custom"
    else:
        if active_preset not in ("30d", "this_month", "3m", "6m", "this_year", "all"):
            active_preset = "6m"

        if active_preset == "30d":
            date_from = (today - timedelta(days=29)).isoformat()
            date_to = today.isoformat()
        elif active_preset == "this_month":
            date_from = today.replace(day=1).isoformat()
            date_to = today.isoformat()
        elif active_preset == "3m":
            date_from = _add_months(today, -2).isoformat()
            date_to = today.isoformat()
        elif active_preset == "6m":
            date_from = _add_months(today, -5).isoformat()
            date_to = today.isoformat()
        elif active_preset == "this_year":
            date_from = date(today.year, 1, 1).isoformat()
            date_to = today.isoformat()
        elif active_preset == "all":
            row = db.execute(
                "SELECT MIN(tx_date) AS min_d, MAX(tx_date) AS max_d FROM transactions WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if row and row["min_d"]:
                date_from = row["min_d"]
                date_to = max(row["max_d"], today.isoformat())
            else:
                date_from = _add_months(today, -5).isoformat()
                date_to = today.isoformat()

    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from

    return {
        "preset": active_preset,
        "date_from": date_from,
        "date_to": date_to,
    }


def _build_range_clause(user_id: int, date_from: str, date_to: str, prefix: str = "") -> tuple[str, list]:
    clauses = [f"{prefix}user_id = ?"]
    params: list = [user_id]
    if date_from:
        clauses.append(f"{prefix}tx_date >= ?")
        params.append(date_from)
    if date_to:
        clauses.append(f"{prefix}tx_date <= ?")
        params.append(date_to)
    return " AND ".join(clauses), params


def _generate_month_buckets(date_from: str, date_to: str, active_months: list[str]) -> list[dict]:
    """Generate chronological monthly buckets covering the range (capped cleanly for huge spans)."""
    if date_from and date_to:
        d_start = datetime.strptime(date_from, "%Y-%m-%d").date().replace(day=1)
        d_end = datetime.strptime(date_to, "%Y-%m-%d").date().replace(day=1)
        months_span = (d_end.year - d_start.year) * 12 + (d_end.month - d_start.month) + 1
        if 1 <= months_span <= 36:
            keys = [_add_months(d_start, i).strftime("%Y-%m") for i in range(months_span)]
        else:
            keys = sorted(set(active_months))
    else:
        keys = sorted(set(active_months))

    buckets = []
    for ym in keys:
        dt = datetime.strptime(ym, "%Y-%m").date()
        buckets.append(
            {
                "key": ym,
                "label": dt.strftime("%b %Y"),
                "short_label": dt.strftime("%b %y") if len(keys) > 6 else dt.strftime("%b"),
            }
        )
    return buckets


def get_previous_month_comparison(
    db: sqlite3.Connection,
    user_id: int,
    ref_date: date | None = None,
) -> dict:
    """Compare current calendar month totals with the previous calendar month."""
    today = ref_date or date.today()
    cur_start, cur_end, cur_label = _month_bounds(today)
    prev_start, prev_end, prev_label = _month_bounds(_add_months(today, -1))

    def _fetch_totals(start_iso: str, end_iso: str) -> tuple[Decimal, Decimal]:
        row = db.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0) AS inc,
                COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS exp
            FROM transactions
            WHERE user_id = ? AND tx_date >= ? AND tx_date < ?
            """,
            (user_id, start_iso, end_iso),
        ).fetchone()
        return _to_dec(row["inc"]), _to_dec(row["exp"])

    cur_inc, cur_exp = _fetch_totals(cur_start, cur_end)
    prev_inc, prev_exp = _fetch_totals(prev_start, prev_end)
    cur_sav = cur_inc - cur_exp
    prev_sav = prev_inc - prev_exp

    return {
        "current_label": cur_label,
        "previous_label": prev_label,
        "current_income": _to_money(cur_inc),
        "previous_income": _to_money(prev_inc),
        "income_diff": _to_money(cur_inc - prev_inc),
        "income_pct": _pct_change(cur_inc, prev_inc),
        "current_expenses": _to_money(cur_exp),
        "previous_expenses": _to_money(prev_exp),
        "expense_diff": _to_money(cur_exp - prev_exp),
        "expense_pct": _pct_change(cur_exp, prev_exp),
        "current_savings": _to_money(cur_sav),
        "previous_savings": _to_money(prev_sav),
        "savings_diff": _to_money(cur_sav - prev_sav),
        "savings_pct": _pct_change(cur_sav, prev_sav),
        "has_previous_data": prev_inc > 0 or prev_exp > 0,
    }


def get_weekly_spending(
    db: sqlite3.Connection,
    user_id: int,
    date_from: str,
    date_to: str,
) -> dict:
    """Group expense totals into Monday-starting weekly buckets inside the date range."""
    where_sql, params = _build_range_clause(user_id, date_from, date_to)
    rows = db.execute(
        f"""
        SELECT tx_date, amount
        FROM transactions
        WHERE {where_sql} AND type = 'expense'
        ORDER BY tx_date ASC
        """,
        params,
    ).fetchall()

    totals_by_week: dict[date, Decimal] = {}
    for row in rows:
        try:
            d = datetime.strptime(row["tx_date"], "%Y-%m-%d").date()
        except ValueError:
            continue
        monday = d - timedelta(days=d.weekday())
        totals_by_week[monday] = totals_by_week.get(monday, Decimal("0")) + _to_dec(row["amount"])

    if not totals_by_week:
        return {"labels": [], "full_labels": [], "values": [], "has_data": False}

    min_week = min(totals_by_week.keys())
    max_week = max(totals_by_week.keys())
    span_weeks = ((max_week - min_week).days // 7) + 1

    if span_weeks <= 16:
        weeks = [min_week + timedelta(days=7 * i) for i in range(span_weeks)]
    else:
        weeks = sorted(totals_by_week.keys())[-16:]

    labels = [w.strftime("%d %b") for w in weeks]
    full_labels = [f"{w.strftime('%d %b %Y')} – {(w + timedelta(days=6)).strftime('%d %b %Y')}" for w in weeks]
    values = [_to_money(totals_by_week.get(w, Decimal("0"))) for w in weeks]

    return {
        "labels": labels,
        "full_labels": full_labels,
        "values": values,
        "has_data": True,
    }


def get_analytics_payload(
    db: sqlite3.Connection,
    user_id: int,
    date_from: str,
    date_to: str,
    ref_date: date | None = None,
) -> dict:
    """Build the full Analytics dataset strictly from the authenticated user's records."""
    where_sql, params = _build_range_clause(user_id, date_from, date_to)

    # Summary totals
    tot = db.execute(
        f"""
        SELECT
            COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0) AS income,
            COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS expenses,
            COUNT(*) AS tx_count
        FROM transactions
        WHERE {where_sql}
        """,
        params,
    ).fetchone()

    inc_dec = _to_dec(tot["income"])
    exp_dec = _to_dec(tot["expenses"])
    sav_dec = inc_dec - exp_dec
    savings_rate = float(round((sav_dec / inc_dec) * Decimal("100"), 1)) if inc_dec > 0 else None

    # Monthly series
    m_rows = db.execute(
        f"""
        SELECT
            substr(tx_date, 1, 7) AS ym,
            COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0) AS income,
            COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS expenses
        FROM transactions
        WHERE {where_sql}
        GROUP BY substr(tx_date, 1, 7)
        ORDER BY substr(tx_date, 1, 7) ASC
        """,
        params,
    ).fetchall()
    m_lookup = {r["ym"]: (_to_dec(r["income"]), _to_dec(r["expenses"])) for r in m_rows}
    buckets = _generate_month_buckets(date_from, date_to, list(m_lookup.keys()))

    monthly = {
        "labels": [b["short_label"] for b in buckets],
        "full_labels": [b["label"] for b in buckets],
        "income": [_to_money(m_lookup.get(b["key"], (Decimal("0"), Decimal("0")))[0]) for b in buckets],
        "expenses": [_to_money(m_lookup.get(b["key"], (Decimal("0"), Decimal("0")))[1]) for b in buckets],
        "savings": [
            _to_money(
                m_lookup.get(b["key"], (Decimal("0"), Decimal("0")))[0]
                - m_lookup.get(b["key"], (Decimal("0"), Decimal("0")))[1]
            )
            for b in buckets
        ],
        "has_data": bool(m_rows),
    }

    # Category breakdown (expenses only)
    cat_where, cat_params = _build_range_clause(user_id, date_from, date_to, prefix="t.")
    c_rows = db.execute(
        f"""
        SELECT
            t.category_name AS name,
            COALESCE(MAX(c.color), '#94a3b8') AS color,
            SUM(t.amount) AS total,
            COUNT(*) AS count
        FROM transactions t
        LEFT JOIN categories c ON c.id = t.category_id
        WHERE {cat_where} AND t.type = 'expense'
        GROUP BY t.category_name
        ORDER BY total DESC
        """,
        cat_params,
    ).fetchall()

    categories = []
    for r in c_rows:
        total_dec = _to_dec(r["total"])
        pct = float(round((total_dec / exp_dec) * Decimal("100"), 1)) if exp_dec > 0 else 0.0
        categories.append(
            {
                "name": r["name"],
                "color": r["color"],
                "total": _to_money(total_dec),
                "count": int(r["count"]),
                "percentage": pct,
            }
        )

    highest_category = categories[0] if categories else None
    weekly = get_weekly_spending(db, user_id, date_from, date_to)
    comparison = get_previous_month_comparison(db, user_id, ref_date=ref_date)

    return {
        "date_from": date_from,
        "date_to": date_to,
        "summary": {
            "total_income": _to_money(inc_dec),
            "total_expenses": _to_money(exp_dec),
            "net_savings": _to_money(sav_dec),
            "savings_rate": savings_rate,
            "tx_count": int(tot["tx_count"] or 0),
            "highest_category": highest_category,
        },
        "monthly": monthly,
        "categories": categories,
        "weekly": weekly,
        "comparison": comparison,
    }
