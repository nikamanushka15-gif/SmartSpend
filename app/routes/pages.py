"""Routes for upcoming Phase 2+ modules so every sidebar item loads cleanly."""

from flask import Blueprint, render_template

from app.constants import UPCOMING_PAGES
from app.security import login_required

bp = Blueprint("pages", __name__)


def _render_upcoming(key: str):
    meta = UPCOMING_PAGES[key]
    return render_template(
        "pages/coming_soon.html",
        active_nav=key,
        page_title=meta["title"],
        page_subtitle=f"Scheduled for {meta['phase']}",
        meta=meta,
    )


@bp.route("/budgets")
@login_required
def budgets():
    return _render_upcoming("budgets")


@bp.route("/analytics")
@login_required
def analytics():
    return _render_upcoming("analytics")


@bp.route("/savings")
@login_required
def savings():
    return _render_upcoming("savings")


@bp.route("/recurring")
@login_required
def recurring():
    return _render_upcoming("recurring")


@bp.route("/splits")
@login_required
def splits():
    return _render_upcoming("splits")


@bp.route("/calendar")
@login_required
def calendar():
    return _render_upcoming("calendar")


@bp.route("/shopping")
@login_required
def shopping():
    return _render_upcoming("shopping")


@bp.route("/assistant")
@login_required
def assistant():
    return _render_upcoming("assistant")


@bp.route("/reports")
@login_required
def reports():
    return _render_upcoming("reports")


@bp.route("/notifications")
@login_required
def notifications():
    return _render_upcoming("notifications")


@bp.route("/settings")
@login_required
def settings():
    return _render_upcoming("settings")
