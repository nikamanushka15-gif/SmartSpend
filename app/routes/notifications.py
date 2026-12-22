"""In-app Notification Center routes."""

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from app.db import get_db
from app.security import login_required
from app.services.notifications import (
    clear_notifications,
    delete_notification,
    get_notifications,
    get_unread_count,
    mark_all_read,
    mark_notification_read,
)
from app.services.whatsapp import (
    get_whatsapp_preferences,
    is_webhook_configured,
    is_whatsapp_configured,
)

bp = Blueprint("notifications", __name__)


@bp.route("/notifications")
@login_required
def index():
    db = get_db()
    user_id = g.user["id"]

    status_filter = request.args.get("filter", "all").strip().lower()
    if status_filter not in ("all", "unread", "read"):
        status_filter = "all"

    items = get_notifications(db, user_id, status=status_filter)
    unread_count = get_unread_count(db, user_id)
    total_count = len(get_notifications(db, user_id, status="all"))

    return render_template(
        "notifications/index.html",
        active_nav="notifications",
        page_title="Notifications",
        page_subtitle="Budget threshold alerts and in-app reminders",
        notifications=items,
        status_filter=status_filter,
        unread_count=unread_count,
        total_count=total_count,
        wa_connected=is_whatsapp_configured(current_app.config),
        wa_webhook_connected=is_webhook_configured(current_app.config),
        wa_prefs=get_whatsapp_preferences(db, user_id),
    )


@bp.route("/notifications/<int:notif_id>/read", methods=["POST"])
@login_required
def mark_read(notif_id: int):
    db = get_db()
    updated = mark_notification_read(db, g.user["id"], notif_id)
    if updated:
        flash("Notification marked as read.", "success")
    else:
        flash("Notification not found or already read.", "info")
    return redirect(url_for("notifications.index", filter=request.form.get("filter", "all")))


@bp.route("/notifications/mark-all-read", methods=["POST"])
@login_required
def mark_all():
    db = get_db()
    count = mark_all_read(db, g.user["id"])
    if count:
        flash(f"Marked {count} notification{'s' if count != 1 else ''} as read.", "success")
    else:
        flash("No unread notifications to mark.", "info")
    return redirect(url_for("notifications.index"))


@bp.route("/notifications/<int:notif_id>/delete", methods=["POST"])
@login_required
def delete(notif_id: int):
    db = get_db()
    deleted = delete_notification(db, g.user["id"], notif_id)
    if deleted:
        flash("Notification removed.", "success")
    else:
        flash("Notification not found.", "error")
    return redirect(url_for("notifications.index", filter=request.form.get("filter", "all")))


@bp.route("/notifications/clear", methods=["POST"])
@login_required
def clear():
    db = get_db()
    scope = request.form.get("scope", "all").strip().lower()
    if scope not in ("all", "read"):
        scope = "all"
    count = clear_notifications(db, g.user["id"], scope=scope)
    if count:
        label = "read notifications" if scope == "read" else "notifications"
        flash(f"Cleared {count} {label}.", "success")
    else:
        flash("No notifications to clear.", "info")
    return redirect(url_for("notifications.index"))
