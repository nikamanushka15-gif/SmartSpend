"""Budget progress calculations and threshold notification generation."""

import calendar
from datetime import date, datetime
from decimal import Decimal, ROUND_DOWN
import sqlite3

from flask import current_app, has_app_context

from app.constants import CURRENCY_SYMBOLS, DEFAULT_CURRENCY
from app.services.notifications import create_notification
from app.services.whatsapp import send_user_whatsapp_alert


def current_period_month() -> str:
    """Return the current calendar month formatted as YYYY-MM."""
    return date.today().strftime("%Y-%m")


def validate_period_month(raw: str) -> str | None:
    """Validate and normalize a YYYY-MM period string."""
    if not raw:
        return None
    try:
        dt = datetime.strptime(str(raw).strip(), "%Y-%m")
    except ValueError:
        return None
    return dt.strftime("%Y-%m")


def month_bounds_from_period(period_month: str) -> tuple[str, str, str]:
    """Return (start_iso, next_month_start_iso, readable_label) for YYYY-MM."""
    dt = datetime.strptime(period_month, "%Y-%m").date()
    start = dt.replace(day=1)
    if start.month == 12:
        next_start = date(start.year + 1, 1, 1)
    else:
        next_start = date(start.year, start.month + 1, 1)
    return start.isoformat(), next_start.isoformat(), start.strftime("%B %Y")


def adjacent_months(period_month: str) -> tuple[str, str]:
    """Return (prev_month, next_month) as YYYY-MM strings."""
    dt = datetime.strptime(period_month, "%Y-%m").date()
    prev_dt = date(dt.year - 1, 12, 1) if dt.month == 1 else date(dt.year, dt.month - 1, 1)
    next_dt = date(dt.year + 1, 1, 1) if dt.month == 12 else date(dt.year, dt.month + 1, 1)
    return prev_dt.strftime("%Y-%m"), next_dt.strftime("%Y-%m")


def _to_dec(value) -> Decimal:
    return Decimal(str(value or 0))


def get_budgets_with_progress(db: sqlite3.Connection, user_id: int, period_month: str) -> list[dict]:
    """
    Fetch all budgets for a user and month, computing spent, remaining,
    percentage used, and status directly from real expense records.
    """
    start_iso, next_start_iso, period_label = month_bounds_from_period(period_month)

    rows = db.execute(
        """
        SELECT
            b.id,
            b.user_id,
            b.category_id,
            b.name,
            b.period_month,
            b.amount,
            COALESCE(c.name, 'All Expenses') AS category_name,
            COALESCE(c.color, '#38bdf8') AS category_color
        FROM budgets b
        LEFT JOIN categories c ON c.id = b.category_id
        WHERE b.user_id = ? AND b.period_month = ?
        ORDER BY (b.category_id IS NULL) DESC, lower(COALESCE(c.name, b.name)) ASC
        """,
        (user_id, period_month),
    ).fetchall()

    if not rows:
        return []

    # Aggregate real expenses for this user and month once (avoids N+1 queries)
    exp_rows = db.execute(
        """
        SELECT category_id, COALESCE(SUM(amount), 0) AS total
        FROM transactions
        WHERE user_id = ? AND type = 'expense' AND tx_date >= ? AND tx_date < ?
        GROUP BY category_id
        """,
        (user_id, start_iso, next_start_iso),
    ).fetchall()

    by_category: dict[int | None, Decimal] = {}
    total_month_expenses = Decimal("0")
    for er in exp_rows:
        amt = _to_dec(er["total"])
        by_category[er["category_id"]] = amt
        total_month_expenses += amt

    items: list[dict] = []
    for row in rows:
        budget_dec = _to_dec(row["amount"])
        is_overall = row["category_id"] is None
        spent_dec = total_month_expenses if is_overall else by_category.get(row["category_id"], Decimal("0"))
        remaining_dec = budget_dec - spent_dec

        if budget_dec > 0:
            pct_dec = (spent_dec / budget_dec) * Decimal("100")
            pct = float(round(pct_dec, 1))
        else:
            pct = 0.0

        # Exact threshold comparison avoids rounding 79.99% into 80%
        if spent_dec > budget_dec:
            status = "exceeded"
        elif spent_dec * Decimal("100") >= budget_dec * Decimal("80"):
            status = "warning"
        else:
            status = "ok"

        items.append(
            {
                "id": int(row["id"]),
                "name": row["name"],
                "category_id": row["category_id"],
                "category_name": row["category_name"],
                "category_color": row["category_color"],
                "is_overall": is_overall,
                "period_month": row["period_month"],
                "period_label": period_label,
                "budget_amount": float(round(budget_dec, 2)),
                "spent": float(round(spent_dec, 2)),
                "remaining": float(round(remaining_dec, 2)),
                "percentage": pct,
                "bar_percentage": min(100.0, max(0.0, pct)),
                "status": status,
            }
        )

    return items


def get_budget_summary(budgets: list[dict]) -> dict:
    """Summarize budget health without double-counting overall vs category budgets."""
    overall = next((b for b in budgets if b["is_overall"]), None)
    category_budgets = [b for b in budgets if not b["is_overall"]]

    cat_budgeted = sum((_to_dec(b["budget_amount"]) for b in category_budgets), Decimal("0"))
    cat_spent = sum((_to_dec(b["spent"]) for b in category_budgets), Decimal("0"))

    return {
        "count": len(budgets),
        "on_track_count": sum(1 for b in budgets if b["status"] == "ok"),
        "warning_count": sum(1 for b in budgets if b["status"] == "warning"),
        "exceeded_count": sum(1 for b in budgets if b["status"] == "exceeded"),
        "overall_budget": overall,
        "category_count": len(category_budgets),
        "category_budgeted": float(round(cat_budgeted, 2)),
        "category_spent": float(round(cat_spent, 2)),
    }


def compute_pocket_money(
    budgets: list[dict],
    period_month: str | None = None,
    ref_date: date | None = None,
) -> dict:
    """
    Calculate Pocket Money Mode:
        safe_daily_spend = remaining overall budget / days left (including today).

    Uses ROUND_DOWN so spending the displayed daily amount every remaining day
    never exceeds the budget. Handles no budget, overspending, exhausted,
    past months, and future months cleanly.
    """
    today = ref_date or date.today()
    period = validate_period_month(period_month or "") or today.strftime("%Y-%m")
    year, month = int(period[:4]), int(period[5:7])
    days_in_month = calendar.monthrange(year, month)[1]
    today_ym = today.strftime("%Y-%m")

    if period < today_ym:
        days_left = 0
        month_phase = "past"
    elif period > today_ym:
        days_left = days_in_month
        month_phase = "future"
    else:
        days_left = (days_in_month - today.day) + 1  # includes today
        month_phase = "current"

    overall = next((b for b in budgets if b["is_overall"]), None)
    if overall is None:
        return {
            "status": "no_budget",
            "period_month": period,
            "month_phase": month_phase,
            "days_in_month": days_in_month,
            "days_left": days_left,
            "budget_amount": None,
            "spent": None,
            "remaining": None,
            "overspent_by": 0.0,
            "safe_daily_spend": None,
            "budget_name": None,
        }

    budget_dec = _to_dec(overall["budget_amount"])
    spent_dec = _to_dec(overall["spent"])
    remaining_dec = budget_dec - spent_dec

    if month_phase == "past":
        status = "overspent" if remaining_dec < 0 else "past_month"
        safe_daily = None
    elif remaining_dec < 0:
        status = "overspent"
        safe_daily = 0.0
    elif remaining_dec == 0:
        status = "exhausted"
        safe_daily = 0.0
    else:
        status = "ok"
        safe_daily = float((remaining_dec / Decimal(days_left)).quantize(Decimal("0.01"), rounding=ROUND_DOWN))

    return {
        "status": status,
        "period_month": period,
        "month_phase": month_phase,
        "days_in_month": days_in_month,
        "days_left": days_left,
        "budget_amount": float(round(budget_dec, 2)),
        "spent": float(round(spent_dec, 2)),
        "remaining": float(round(remaining_dec, 2)),
        "overspent_by": float(round(abs(remaining_dec), 2)) if remaining_dec < 0 else 0.0,
        "safe_daily_spend": safe_daily,
        "budget_name": overall["name"],
    }


def _budget_impact_entry(b: dict, price_dec: Decimal) -> dict:
    """Compute before/after impact of adding price_dec to a single budget."""
    limit_dec = _to_dec(b["budget_amount"])
    before_spent = _to_dec(b["spent"])
    after_spent = before_spent + price_dec
    before_rem = limit_dec - before_spent
    after_rem = limit_dec - after_spent

    after_pct = float(round((after_spent / limit_dec) * Decimal("100"), 1)) if limit_dec > 0 else 0.0
    if after_spent > limit_dec:
        after_status = "exceeded"
    elif after_spent * Decimal("100") >= limit_dec * Decimal("80"):
        after_status = "warning"
    else:
        after_status = "ok"

    return {
        "name": b["name"],
        "scope": "overall" if b["is_overall"] else b["category_name"],
        "budget_amount": float(round(limit_dec, 2)),
        "before_spent": float(round(before_spent, 2)),
        "before_remaining": float(round(before_rem, 2)),
        "before_pct": b["percentage"],
        "before_status": b["status"],
        "after_spent": float(round(after_spent, 2)),
        "after_remaining": float(round(after_rem, 2)),
        "after_pct": after_pct,
        "after_status": after_status,
        "over_by": float(round(abs(after_rem), 2)) if after_rem < 0 else 0.0,
    }


def evaluate_purchase_impact(
    db: sqlite3.Connection,
    user_id: int,
    price: float,
    category_id: int | None = None,
    period_month: str | None = None,
    ref_date: date | None = None,
) -> dict:
    """
    Evaluate how a prospective purchase of `price` in `category_id` affects
    both the category budget and the overall monthly budget (plus safe daily spend).
    """
    period = validate_period_month(period_month or "") or current_period_month()
    price_dec = _to_dec(price)
    budgets = get_budgets_with_progress(db, user_id, period)

    overall_b = next((b for b in budgets if b["is_overall"]), None)
    cat_b = next((b for b in budgets if not b["is_overall"] and category_id is not None and b["category_id"] == category_id), None)

    overall_impact = _budget_impact_entry(overall_b, price_dec) if overall_b else None
    category_impact = _budget_impact_entry(cat_b, price_dec) if cat_b else None

    daily_before = compute_pocket_money(budgets, period_month=period, ref_date=ref_date)["safe_daily_spend"]
    daily_after = None
    if overall_b is not None:
        simulated = [
            {**b, "spent": float(_to_dec(b["spent"]) + price_dec)} if b["is_overall"] else b
            for b in budgets
        ]
        daily_after = compute_pocket_money(simulated, period_month=period, ref_date=ref_date)["safe_daily_spend"]

    impacts = [i for i in (category_impact, overall_impact) if i is not None]
    if not impacts:
        verdict = "no_budget"
        message = "No matching category or overall budget is set for this month."
    elif any(i["after_status"] == "exceeded" for i in impacts):
        verdict = "over_budget"
        over_scopes = [i["scope"] for i in impacts if i["after_status"] == "exceeded"]
        message = f"Buying this would exceed your {' and '.join(over_scopes)} budget."
    elif any(i["after_status"] == "warning" for i in impacts):
        verdict = "caution"
        warn_scopes = [i["scope"] for i in impacts if i["after_status"] == "warning"]
        message = f"Affordable, but it pushes your {' and '.join(warn_scopes)} budget to 80%+."
    else:
        verdict = "affordable"
        message = "Fits comfortably within your configured budget(s)."

    return {
        "ok": True,
        "period_month": period,
        "price": float(round(price_dec, 2)),
        "verdict": verdict,
        "message": message,
        "category_impact": category_impact,
        "overall_impact": overall_impact,
        "daily_spend_before": daily_before,
        "daily_spend_after": daily_after,
    }


def _get_user_currency_symbol(db: sqlite3.Connection, user_id: int) -> str:
    row = db.execute("SELECT currency FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
    code = row["currency"] if row else DEFAULT_CURRENCY
    return CURRENCY_SYMBOLS.get(code, "₹")


def sync_budget_notifications(
    db: sqlite3.Connection,
    user_id: int,
    period_month: str | None = None,
    currency_symbol: str | None = None,
) -> int:
    """
    Evaluate budgets against real expenses and emit deduplicated in-app alerts
    at >= 80% usage and when exceeded (> 100%).

    Returns the number of newly created notifications.
    """
    if period_month:
        periods = [period_month]
    else:
        rows = db.execute(
            "SELECT DISTINCT period_month FROM budgets WHERE user_id = ?",
            (user_id,),
        ).fetchall()
        periods = [r["period_month"] for r in rows]

    if not periods:
        return 0

    symbol = currency_symbol or _get_user_currency_symbol(db, user_id)
    created = 0
    wa_queue: list[dict] = []

    for period in periods:
        budgets = get_budgets_with_progress(db, user_id, period)
        for b in budgets:
            scope_label = "overall monthly" if b["is_overall"] else f"{b['category_name']} category"
            if b["status"] == "exceeded":
                over_by = float(round(_to_dec(b["spent"]) - _to_dec(b["budget_amount"]), 2))
                dedup_key = f"budget:{b['id']}:{period}:exceeded"
                inserted = create_notification(
                    db,
                    user_id=user_id,
                    budget_id=b["id"],
                    notif_type="budget_exceeded",
                    severity="danger",
                    period_month=period,
                    dedup_key=dedup_key,
                    title=f"Budget Exceeded: {b['name']}",
                    message=(
                        f"Your {scope_label} budget for {b['period_label']} has been exceeded. "
                        f"Spent {symbol}{b['spent']:,.2f} of {symbol}{b['budget_amount']:,.2f} "
                        f"({b['percentage']}%, over by {symbol}{over_by:,.2f})."
                    ),
                )
                if inserted:
                    created += 1
                    wa_label = (
                        b["name"]
                        if (
                            ("overall" in b["name"].lower())
                            if b["is_overall"]
                            else (b["category_name"].lower() in b["name"].lower())
                        )
                        else f"{b['name']} ({'overall' if b['is_overall'] else b['category_name']})"
                    )
                    wa_queue.append(
                        {
                            "alert_type": "budget_exceeded",
                            "dedup_key": f"wa:{dedup_key}",
                            "params": [
                                wa_label,
                                "EXCEEDED",
                                f"{b['percentage']}%",
                                f"{symbol}{b['spent']:,.2f}",
                                f"{symbol}{b['budget_amount']:,.2f}",
                            ],
                        }
                    )
            elif b["status"] == "warning":
                dedup_key = f"budget:{b['id']}:{period}:warning_80"
                inserted = create_notification(
                    db,
                    user_id=user_id,
                    budget_id=b["id"],
                    notif_type="budget_warning",
                    severity="warning",
                    period_month=period,
                    dedup_key=dedup_key,
                    title=f"Budget 80% Reached: {b['name']}",
                    message=(
                        f"Your {scope_label} budget for {b['period_label']} has reached "
                        f"{b['percentage']}% usage ({symbol}{b['spent']:,.2f} of "
                        f"{symbol}{b['budget_amount']:,.2f}). Remaining: {symbol}{b['remaining']:,.2f}."
                    ),
                )
                if inserted:
                    created += 1
                    wa_label = (
                        b["name"]
                        if (
                            ("overall" in b["name"].lower())
                            if b["is_overall"]
                            else (b["category_name"].lower() in b["name"].lower())
                        )
                        else f"{b['name']} ({'overall' if b['is_overall'] else b['category_name']})"
                    )
                    wa_queue.append(
                        {
                            "alert_type": "budget_80",
                            "dedup_key": f"wa:{dedup_key}",
                            "params": [
                                wa_label,
                                "80% warning",
                                f"{b['percentage']}%",
                                f"{symbol}{b['spent']:,.2f}",
                                f"{symbol}{b['budget_amount']:,.2f}",
                            ],
                        }
                    )

    if created:
        db.commit()

    # Dispatch WhatsApp alerts safely without ever blocking or breaking budget updates
    if wa_queue and has_app_context():
        template_name = str(
            current_app.config.get("WHATSAPP_TEMPLATE_BUDGET_ALERT") or "smartspend_budget_alert"
        ).strip()
        for item in wa_queue:
            try:
                send_user_whatsapp_alert(
                    db,
                    user_id=user_id,
                    alert_type=item["alert_type"],
                    template_name=template_name,
                    body_params=item["params"],
                    dedup_key=item["dedup_key"],
                    config=current_app.config,
                )
            except Exception:
                continue

    return created
