"""Dashboard routes and real-time JSON chart endpoints."""

from datetime import date
from flask import Blueprint, g, jsonify, render_template, request

from app.constants import CURRENCY_SYMBOLS, PAYMENT_METHODS
from app.db import get_db
from app.security import login_required
from app.services.budgets import compute_pocket_money, current_period_month, get_budgets_with_progress
from app.services.savings import get_savings_goals_with_progress
from app.services.finance import (
    build_smart_insights,
    get_dashboard_summary,
    get_expense_category_breakdown,
    get_monthly_series,
    get_recent_transactions,
    get_user_categories,
)

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def index():
    # Logged-out visitors see the public landing page; logged-in users see the dashboard.
    if g.user is None:
        return render_template("landing/index.html")

    db = get_db()
    user_id = g.user["id"]
    currency = g.user_settings["currency"]
    symbol = CURRENCY_SYMBOLS.get(currency, "₹")

    summary = get_dashboard_summary(db, user_id)
    month_categories = get_expense_category_breakdown(db, user_id, scope="month")
    recent_transactions = get_recent_transactions(db, user_id, limit=8)
    dashboard_budgets = get_budgets_with_progress(db, user_id, current_period_month())
    pocket_money = compute_pocket_money(dashboard_budgets, period_month=current_period_month())
    dashboard_goals = get_savings_goals_with_progress(db, user_id)
    insights = build_smart_insights(summary, month_categories, currency_symbol=symbol)

    # Append factual budget threshold insights from real current-month budgets
    for b in dashboard_budgets:
        if b["status"] == "exceeded":
            insights.append(
                {
                    "kind": "fact",
                    "badge": "Budget Alert",
                    "tone": "danger",
                    "text": (
                        f"Your budget \"{b['name']}\" has been exceeded at {b['percentage']}% "
                        f"({symbol}{b['spent']:,.2f} of {symbol}{b['budget_amount']:,.2f})."
                    ),
                }
            )
        elif b["status"] == "warning":
            insights.append(
                {
                    "kind": "fact",
                    "badge": "Budget Alert",
                    "tone": "warning",
                    "text": (
                        f"Your budget \"{b['name']}\" has reached {b['percentage']}% usage "
                        f"({symbol}{b['remaining']:,.2f} remaining)."
                    ),
                }
            )

    expense_categories = get_user_categories(db, user_id, kind="expense")
    income_sources = get_user_categories(db, user_id, kind="income")

    return render_template(
        "dashboard/index.html",
        active_nav="dashboard",
        page_title="Dashboard",
        page_subtitle=f"Financial overview for {summary['month_label']}",
        summary=summary,
        month_categories=month_categories,
        recent_transactions=recent_transactions,
        dashboard_budgets=dashboard_budgets,
        pocket_money=pocket_money,
        dashboard_goals=dashboard_goals,
        insights=insights,
        expense_categories=expense_categories,
        income_sources=income_sources,
        payment_methods=PAYMENT_METHODS,
        today_iso=date.today().isoformat(),
    )


@bp.route("/api/dashboard/charts")
@login_required
def dashboard_charts_api():
    """Return real database-backed series for Dashboard Chart.js visualizations."""
    db = get_db()
    user_id = g.user["id"]

    scope = request.args.get("scope", "month")
    if scope not in ("month", "all"):
        scope = "month"

    try:
        months = int(request.args.get("months", "6"))
    except ValueError:
        months = 6
    months = max(3, min(months, 12))

    summary = get_dashboard_summary(db, user_id)
    monthly = get_monthly_series(db, user_id, months=months)
    categories = get_expense_category_breakdown(db, user_id, scope=scope)

    return jsonify(
        {
            "currency": g.user_settings["currency"],
            "currency_symbol": CURRENCY_SYMBOLS.get(g.user_settings["currency"], "₹"),
            "scope": scope,
            "month_label": summary["month_label"],
            "monthly": monthly,
            "categories": categories,
        }
    )
