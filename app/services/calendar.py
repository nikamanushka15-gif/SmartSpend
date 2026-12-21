"""Financial Calendar data builders for Month, Week, and Day views."""

import calendar as pycal
from datetime import date, datetime, timedelta
from decimal import Decimal
import sqlite3

from app.services.recurring import advance_due_date


def _to_dec(val) -> Decimal:
    return Decimal(str(val or 0))


def _to_money(val) -> float:
    return float(round(_to_dec(val), 2))


def _project_upcoming_recurring(
    db: sqlite3.Connection,
    user_id: int,
    range_start: date,
    range_end: date,
) -> dict[str, list[dict]]:
    """
    Project active recurring schedules onto calendar dates within [range_start, range_end]
    without inserting duplicate rows or modifying the database.
    """
    schedules = db.execute(
        """
        SELECT r.id, r.title, r.amount, r.category_name, r.frequency,
               r.start_date, r.next_due_date, r.anchor_day, r.payment_method,
               COALESCE(c.color, '#fbbf24') AS category_color
        FROM recurring_expenses r
        LEFT JOIN categories c ON c.id = r.category_id
        WHERE r.user_id = ? AND r.status = 'active'
        ORDER BY r.next_due_date ASC, r.id ASC
        """,
        (user_id,),
    ).fetchall()

    end_iso = range_end.isoformat()
    start_iso = range_start.isoformat()
    by_date: dict[str, list[dict]] = {}

    for s in schedules:
        anchor_month = datetime.strptime(s["start_date"], "%Y-%m-%d").month
        anchor_day = int(s["anchor_day"])
        cur = s["next_due_date"]
        steps = 0
        # Safe cap avoids runaway loops on daily schedules spanning many years
        while cur <= end_iso and steps < 62:
            steps += 1
            if cur >= start_iso:
                by_date.setdefault(cur, []).append(
                    {
                        "id": int(s["id"]),
                        "title": s["title"],
                        "amount": _to_money(s["amount"]),
                        "category_name": s["category_name"],
                        "category_color": s["category_color"],
                        "frequency": s["frequency"],
                        "payment_method": s["payment_method"],
                        "due_date": cur,
                    }
                )
            cur = advance_due_date(cur, s["frequency"], anchor_day, anchor_month)

    return by_date


def _fetch_tx_by_date(
    db: sqlite3.Connection,
    user_id: int,
    start_iso: str,
    end_iso: str,
) -> tuple[dict[str, list[dict]], dict[str, dict]]:
    """Fetch user transactions inside [start_iso, end_iso] grouped by date with daily totals."""
    rows = db.execute(
        """
        SELECT
            t.id, t.type, t.title, t.amount, t.category_id, t.category_name,
            t.tx_date, t.payment_method, t.notes,
            COALESCE(c.color, '#94a3b8') AS category_color
        FROM transactions t
        LEFT JOIN categories c ON c.id = t.category_id
        WHERE t.user_id = ? AND t.tx_date >= ? AND t.tx_date <= ?
        ORDER BY t.tx_date ASC, t.id DESC
        """,
        (user_id, start_iso, end_iso),
    ).fetchall()

    by_date: dict[str, list[dict]] = {}
    totals_dec: dict[str, dict[str, Decimal]] = {}

    for r in rows:
        d = r["tx_date"]
        amt = _to_dec(r["amount"])
        by_date.setdefault(d, []).append(dict(r))
        bucket = totals_dec.setdefault(d, {"income": Decimal("0"), "expense": Decimal("0")})
        if r["type"] == "income":
            bucket["income"] += amt
        else:
            bucket["expense"] += amt

    totals: dict[str, dict] = {}
    for d, b in totals_dec.items():
        totals[d] = {
            "income": _to_money(b["income"]),
            "expense": _to_money(b["expense"]),
            "net": _to_money(b["income"] - b["expense"]),
            "count": len(by_date[d]),
        }

    return by_date, totals


def _shift_month(ref: date, delta: int) -> date:
    idx = (ref.year * 12 + (ref.month - 1)) + delta
    y, m_zero = divmod(idx, 12)
    m = m_zero + 1
    day = min(ref.day, pycal.monthrange(y, m)[1])
    return date(y, m, day)


def build_calendar_view(
    db: sqlite3.Connection,
    user_id: int,
    view_mode: str = "month",
    selected_date: date | None = None,
) -> dict:
    """Build real calendar context for month, week, or day views."""
    today = date.today()
    sel = selected_date or today
    sel_iso = sel.isoformat()

    if view_mode not in ("month", "week", "day"):
        view_mode = "month"

    if view_mode == "month":
        cal = pycal.Calendar(firstweekday=0)  # Monday start
        weeks_raw = cal.monthdatescalendar(sel.year, sel.month)
        range_start = weeks_raw[0][0]
        range_end = weeks_raw[-1][-1]
        period_label = sel.strftime("%B %Y")
        prev_date = _shift_month(sel, -1).isoformat()
        next_date = _shift_month(sel, 1).isoformat()
        month_start_iso = date(sel.year, sel.month, 1).isoformat()
        month_end_iso = date(sel.year, sel.month, pycal.monthrange(sel.year, sel.month)[1]).isoformat()
    elif view_mode == "week":
        monday = sel - timedelta(days=sel.weekday())
        sunday = monday + timedelta(days=6)
        weeks_raw = [[monday + timedelta(days=i) for i in range(7)]]
        range_start = monday
        range_end = sunday
        period_label = f"{monday.strftime('%d %b')} – {sunday.strftime('%d %b %Y')}"
        prev_date = (sel - timedelta(days=7)).isoformat()
        next_date = (sel + timedelta(days=7)).isoformat()
        month_start_iso = monday.isoformat()
        month_end_iso = sunday.isoformat()
    else:
        weeks_raw = [[sel]]
        range_start = sel
        range_end = sel
        period_label = sel.strftime("%A, %d %B %Y")
        prev_date = (sel - timedelta(days=1)).isoformat()
        next_date = (sel + timedelta(days=1)).isoformat()
        month_start_iso = sel_iso
        month_end_iso = sel_iso

    tx_by_date, totals_by_date = _fetch_tx_by_date(db, user_id, range_start.isoformat(), range_end.isoformat())
    rec_by_date = _project_upcoming_recurring(db, user_id, range_start, range_end)

    # Period summary strictly over the active month/week/day window (not padding days from adjacent months)
    period_inc = Decimal("0")
    period_exp = Decimal("0")
    for d_iso, t in totals_by_date.items():
        if month_start_iso <= d_iso <= month_end_iso:
            period_inc += _to_dec(t["income"])
            period_exp += _to_dec(t["expense"])

    weeks = []
    for week in weeks_raw:
        row_days = []
        for d in week:
            d_iso = d.isoformat()
            tot = totals_by_date.get(d_iso, {"income": 0.0, "expense": 0.0, "net": 0.0, "count": 0})
            row_days.append(
                {
                    "date": d,
                    "iso": d_iso,
                    "day_num": d.day,
                    "weekday_short": d.strftime("%a"),
                    "in_month": (d.month == sel.month) if view_mode == "month" else True,
                    "is_today": d == today,
                    "is_selected": d == sel,
                    "totals": tot,
                    "transactions": tx_by_date.get(d_iso, []),
                    "upcoming_recurring": rec_by_date.get(d_iso, []),
                }
            )
        weeks.append(row_days)

    selected_totals = totals_by_date.get(sel_iso, {"income": 0.0, "expense": 0.0, "net": 0.0, "count": 0})

    return {
        "view_mode": view_mode,
        "selected_iso": sel_iso,
        "selected_label": sel.strftime("%A, %d %B %Y"),
        "period_label": period_label,
        "prev_date": prev_date,
        "next_date": next_date,
        "today_iso": today.isoformat(),
        "weeks": weeks,
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "selected_transactions": tx_by_date.get(sel_iso, []),
        "selected_recurring": rec_by_date.get(sel_iso, []),
        "selected_totals": selected_totals,
        "period_summary": {
            "income": _to_money(period_inc),
            "expense": _to_money(period_exp),
            "net": _to_money(period_inc - period_exp),
        },
        "upcoming_in_period": [
            item
            for d_iso in sorted(rec_by_date.keys())
            if month_start_iso <= d_iso <= month_end_iso
            for item in rec_by_date[d_iso]
        ],
    }
