"""Recurring Expenses routes: schedule CRUD, pause/resume/cancel, and due processing."""

from datetime import date, datetime
from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

from app.constants import PAYMENT_METHODS
from app.db import get_db
from app.security import login_required, parse_iso_date, parse_positive_amount
from app.services.finance import get_user_categories
from app.services.recurring import (
    ALLOWED_FREQUENCIES,
    FREQUENCIES,
    get_recurring_with_history,
    process_due_recurring,
)

bp = Blueprint("recurring", __name__)


def _validate_recurring_form(db, user_id: int, form, is_edit: bool = False):
    errors = []

    title = form.get("title", "").strip()
    if len(title) < 2 or len(title) > 120:
        errors.append("Title must be between 2 and 120 characters.")

    amount = parse_positive_amount(form.get("amount", ""))
    if amount is None:
        errors.append("Amount must be a valid positive number.")

    frequency = form.get("frequency", "").strip().lower()
    if frequency not in ALLOWED_FREQUENCIES:
        errors.append("Please select a valid frequency (daily, weekly, monthly, or yearly).")

    payment_method = form.get("payment_method", "").strip()
    if payment_method not in PAYMENT_METHODS:
        errors.append("Please select a valid payment method.")

    raw_cat_id = form.get("category_id", "").strip()
    category_row = None
    if not raw_cat_id.isdigit():
        errors.append("Please select a valid expense category.")
    else:
        category_row = db.execute(
            """
            SELECT id, name FROM categories
            WHERE id = ? AND kind = 'expense' AND (user_id IS NULL OR user_id = ?)
            """,
            (int(raw_cat_id), user_id),
        ).fetchone()
        if category_row is None:
            errors.append("Selected category was not found or is not accessible.")

    date_field = "next_due_date" if is_edit else "start_date"
    due_date = parse_iso_date(form.get(date_field, ""))
    if due_date is None:
        errors.append("Please provide a valid date (YYYY-MM-DD).")

    raw_reminder = form.get("reminder_days_before", "2").strip()
    try:
        reminder_days = int(raw_reminder)
        if not (0 <= reminder_days <= 30):
            raise ValueError()
    except ValueError:
        errors.append("Reminder days must be a whole number between 0 and 30.")
        reminder_days = 2

    notes = form.get("notes", "").strip()
    if len(notes) > 300:
        errors.append("Notes must be 300 characters or fewer.")

    if errors:
        return None, errors

    anchor_day = datetime.strptime(due_date, "%Y-%m-%d").day
    return {
        "title": title,
        "amount": amount,
        "category_id": int(category_row["id"]),
        "category_name": category_row["name"],
        "payment_method": payment_method,
        "frequency": frequency,
        "date_value": due_date,
        "anchor_day": anchor_day,
        "reminder_days_before": reminder_days,
        "notes": notes,
    }, []


@bp.route("/recurring")
@login_required
def index():
    db = get_db()
    user_id = g.user["id"]

    # Safely process due occurrences & emit upcoming reminders (strictly idempotent)
    stats = process_due_recurring(db, user_id)
    if stats["generated"]:
        flash(
            f"Generated {stats['generated']} due recurring expense transaction{'s' if stats['generated'] != 1 else ''}.",
            "info",
        )
    if stats["skipped_cap"]:
        flash("Some older schedules still have remaining past-due dates. Click 'Process Due' to continue.", "warning")

    schedules = get_recurring_with_history(db, user_id)
    expense_categories = get_user_categories(db, user_id, kind="expense")

    active_count = sum(1 for s in schedules if s["status"] == "active")
    paused_count = sum(1 for s in schedules if s["status"] == "paused")
    upcoming_count = sum(1 for s in schedules if s["is_upcoming"])

    return render_template(
        "recurring/index.html",
        active_nav="recurring",
        page_title="Recurring Expenses",
        page_subtitle="Automate rent, bills, and subscriptions without duplicate entries",
        schedules=schedules,
        expense_categories=expense_categories,
        payment_methods=PAYMENT_METHODS,
        frequencies=FREQUENCIES,
        active_count=active_count,
        paused_count=paused_count,
        upcoming_count=upcoming_count,
        today_iso=date.today().isoformat(),
    )


@bp.route("/recurring/add", methods=["POST"])
@login_required
def add_schedule():
    db = get_db()
    user_id = g.user["id"]
    data, errors = _validate_recurring_form(db, user_id, request.form, is_edit=False)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("recurring.index"))

    db.execute(
        """
        INSERT INTO recurring_expenses
            (user_id, category_id, title, amount, category_name, payment_method,
             frequency, start_date, next_due_date, anchor_day, reminder_days_before, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
        """,
        (
            user_id,
            data["category_id"],
            data["title"],
            data["amount"],
            data["category_name"],
            data["payment_method"],
            data["frequency"],
            data["date_value"],
            data["date_value"],
            data["anchor_day"],
            data["reminder_days_before"],
            data["notes"],
        ),
    )
    db.commit()
    flash(f"Recurring schedule \"{data['title']}\" created.", "success")
    return redirect(url_for("recurring.index"))


@bp.route("/recurring/<int:rec_id>/edit", methods=["POST"])
@login_required
def edit_schedule(rec_id: int):
    db = get_db()
    user_id = g.user["id"]

    existing = db.execute(
        "SELECT id FROM recurring_expenses WHERE id = ? AND user_id = ?",
        (rec_id, user_id),
    ).fetchone()
    if existing is None:
        flash("Recurring schedule not found.", "error")
        return redirect(url_for("recurring.index"))

    data, errors = _validate_recurring_form(db, user_id, request.form, is_edit=True)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("recurring.index"))

    db.execute(
        """
        UPDATE recurring_expenses
        SET category_id = ?, title = ?, amount = ?, category_name = ?, payment_method = ?,
            frequency = ?, next_due_date = ?, anchor_day = ?, reminder_days_before = ?,
            notes = ?, updated_at = datetime('now')
        WHERE id = ? AND user_id = ?
        """,
        (
            data["category_id"],
            data["title"],
            data["amount"],
            data["category_name"],
            data["payment_method"],
            data["frequency"],
            data["date_value"],
            data["anchor_day"],
            data["reminder_days_before"],
            data["notes"],
            rec_id,
            user_id,
        ),
    )
    db.commit()
    flash(f"Recurring schedule \"{data['title']}\" updated.", "success")
    return redirect(url_for("recurring.index"))


@bp.route("/recurring/<int:rec_id>/status", methods=["POST"])
@login_required
def set_status(rec_id: int):
    db = get_db()
    user_id = g.user["id"]
    new_status = request.form.get("status", "").strip().lower()
    if new_status not in ("active", "paused", "cancelled"):
        flash("Invalid schedule status.", "error")
        return redirect(url_for("recurring.index"))

    row = db.execute(
        "SELECT id, title FROM recurring_expenses WHERE id = ? AND user_id = ?",
        (rec_id, user_id),
    ).fetchone()
    if row is None:
        flash("Recurring schedule not found.", "error")
        return redirect(url_for("recurring.index"))

    db.execute(
        "UPDATE recurring_expenses SET status = ?, updated_at = datetime('now') WHERE id = ? AND user_id = ?",
        (new_status, rec_id, user_id),
    )
    db.commit()
    flash(f"Schedule \"{row['title']}\" is now {new_status}.", "success")
    return redirect(url_for("recurring.index"))


@bp.route("/recurring/<int:rec_id>/delete", methods=["POST"])
@login_required
def delete_schedule(rec_id: int):
    db = get_db()
    user_id = g.user["id"]

    row = db.execute(
        "SELECT id, title FROM recurring_expenses WHERE id = ? AND user_id = ?",
        (rec_id, user_id),
    ).fetchone()
    if row is None:
        flash("Recurring schedule not found.", "error")
        return redirect(url_for("recurring.index"))

    db.execute("DELETE FROM recurring_expenses WHERE id = ? AND user_id = ?", (rec_id, user_id))
    db.commit()
    flash(f"Recurring schedule \"{row['title']}\" deleted. Past generated transactions were kept.", "success")
    return redirect(url_for("recurring.index"))


@bp.route("/recurring/process", methods=["POST"])
@login_required
def process_now():
    db = get_db()
    stats = process_due_recurring(db, g.user["id"])
    flash(
        f"Processed due schedules: {stats['generated']} transaction(s) generated, "
        f"{stats['reminders']} reminder(s) created.",
        "success" if (stats["generated"] or stats["reminders"]) else "info",
    )
    return redirect(url_for("recurring.index"))


@bp.route("/api/recurring/<int:rec_id>", methods=["GET"])
@login_required
def get_schedule_api(rec_id: int):
    db = get_db()
    row = db.execute(
        """
        SELECT id, category_id, title, amount, payment_method, frequency,
               start_date, next_due_date, reminder_days_before, status, notes
        FROM recurring_expenses
        WHERE id = ? AND user_id = ?
        """,
        (rec_id, g.user["id"]),
    ).fetchone()
    if row is None:
        return jsonify({"error": "Recurring schedule not found."}), 404
    return jsonify(dict(row))
