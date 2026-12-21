"""Financial Calendar routes (month, week, and day views)."""

from datetime import date, datetime
from flask import Blueprint, g, render_template, request

from app.constants import PAYMENT_METHODS
from app.db import get_db
from app.security import login_required, parse_iso_date
from app.services.calendar import build_calendar_view
from app.services.finance import get_user_categories

bp = Blueprint("calendar", __name__)


@bp.route("/calendar")
@login_required
def index():
    db = get_db()
    user_id = g.user["id"]

    view_mode = request.args.get("view", "month").strip().lower()
    if view_mode not in ("month", "week", "day"):
        view_mode = "month"

    raw_date = parse_iso_date(request.args.get("date", ""))
    selected_date = datetime.strptime(raw_date, "%Y-%m-%d").date() if raw_date else date.today()

    cal_data = build_calendar_view(db, user_id, view_mode=view_mode, selected_date=selected_date)
    expense_categories = get_user_categories(db, user_id, kind="expense")
    income_sources = get_user_categories(db, user_id, kind="income")

    return render_template(
        "calendar/index.html",
        active_nav="calendar",
        page_title="Financial Calendar",
        page_subtitle=f"{view_mode.capitalize()} view — {cal_data['period_label']}",
        cal=cal_data,
        expense_categories=expense_categories,
        income_sources=income_sources,
        payment_methods=PAYMENT_METHODS,
        today_iso=cal_data["today_iso"],
    )
