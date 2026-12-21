"""Analytics routes and real database-backed JSON endpoint."""

from flask import Blueprint, g, jsonify, render_template, request

from app.constants import CURRENCY_SYMBOLS
from app.db import get_db
from app.security import login_required
from app.services.analytics import get_analytics_payload, resolve_date_range

bp = Blueprint("analytics", __name__)

PRESETS = [
    ("30d", "Last 30 Days"),
    ("this_month", "This Month"),
    ("3m", "3 Months"),
    ("6m", "6 Months"),
    ("this_year", "This Year"),
    ("all", "All Time"),
]


@bp.route("/analytics")
@login_required
def index():
    db = get_db()
    user_id = g.user["id"]

    rng = resolve_date_range(
        db,
        user_id=user_id,
        raw_from=request.args.get("date_from", ""),
        raw_to=request.args.get("date_to", ""),
        preset=request.args.get("preset", ""),
    )
    data = get_analytics_payload(db, user_id, rng["date_from"], rng["date_to"])

    return render_template(
        "analytics/index.html",
        active_nav="analytics",
        page_title="Analytics",
        page_subtitle="Real spending trends, comparisons, and category insights",
        presets=PRESETS,
        active_preset=rng["preset"],
        date_from=rng["date_from"],
        date_to=rng["date_to"],
        summary=data["summary"],
        categories=data["categories"],
        comparison=data["comparison"],
        monthly=data["monthly"],
        weekly=data["weekly"],
    )


@bp.route("/api/analytics/data")
@login_required
def analytics_data_api():
    """Return real analytics JSON series scoped strictly to the logged-in user."""
    db = get_db()
    user_id = g.user["id"]
    currency = g.user_settings["currency"]

    rng = resolve_date_range(
        db,
        user_id=user_id,
        raw_from=request.args.get("date_from", ""),
        raw_to=request.args.get("date_to", ""),
        preset=request.args.get("preset", ""),
    )
    payload = get_analytics_payload(db, user_id, rng["date_from"], rng["date_to"])
    payload["preset"] = rng["preset"]
    payload["currency"] = currency
    payload["currency_symbol"] = CURRENCY_SYMBOLS.get(currency, "₹")
    return jsonify(payload)
