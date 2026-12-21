"""Savings Goals and Contributions routes."""

from datetime import date
from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

from app.db import get_db
from app.security import login_required, parse_iso_date, parse_positive_amount
from app.services.savings import get_savings_goals_with_progress, get_savings_summary

bp = Blueprint("savings", __name__)


def _validate_goal_form(form):
    errors = []
    name = form.get("name", "").strip()
    if len(name) < 2 or len(name) > 80:
        errors.append("Goal name must be between 2 and 80 characters.")

    target_amount = parse_positive_amount(form.get("target_amount", ""))
    if target_amount is None:
        errors.append("Target amount must be a valid positive number.")

    raw_date = form.get("target_date", "").strip()
    target_date = None
    if raw_date:
        target_date = parse_iso_date(raw_date)
        if target_date is None:
            errors.append("Target date must be a valid date (YYYY-MM-DD).")

    notes = form.get("notes", "").strip()
    if len(notes) > 300:
        errors.append("Notes must be 300 characters or fewer.")

    if errors:
        return None, errors

    return {
        "name": name,
        "target_amount": target_amount,
        "target_date": target_date,
        "notes": notes,
    }, []


@bp.route("/savings")
@login_required
def index():
    db = get_db()
    user_id = g.user["id"]
    goals = get_savings_goals_with_progress(db, user_id)
    summary = get_savings_summary(goals)

    return render_template(
        "savings/index.html",
        active_nav="savings",
        page_title="Savings Goals",
        page_subtitle="Set targets, record contributions, and track your progress",
        goals=goals,
        summary=summary,
        today_iso=date.today().isoformat(),
    )


@bp.route("/savings/add", methods=["POST"])
@login_required
def add_goal():
    db = get_db()
    data, errors = _validate_goal_form(request.form)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("savings.index"))

    db.execute(
        """
        INSERT INTO savings_goals (user_id, name, target_amount, target_date, notes)
        VALUES (?, ?, ?, ?, ?)
        """,
        (g.user["id"], data["name"], data["target_amount"], data["target_date"], data["notes"]),
    )
    db.commit()
    flash(f"Savings goal \"{data['name']}\" created.", "success")
    return redirect(url_for("savings.index"))


@bp.route("/savings/<int:goal_id>/edit", methods=["POST"])
@login_required
def edit_goal(goal_id: int):
    db = get_db()
    user_id = g.user["id"]

    existing = db.execute(
        "SELECT id FROM savings_goals WHERE id = ? AND user_id = ?",
        (goal_id, user_id),
    ).fetchone()
    if existing is None:
        flash("Savings goal not found.", "error")
        return redirect(url_for("savings.index"))

    data, errors = _validate_goal_form(request.form)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("savings.index"))

    db.execute(
        """
        UPDATE savings_goals
        SET name = ?, target_amount = ?, target_date = ?, notes = ?, updated_at = datetime('now')
        WHERE id = ? AND user_id = ?
        """,
        (data["name"], data["target_amount"], data["target_date"], data["notes"], goal_id, user_id),
    )
    db.commit()
    flash(f"Savings goal \"{data['name']}\" updated.", "success")
    return redirect(url_for("savings.index"))


@bp.route("/savings/<int:goal_id>/delete", methods=["POST"])
@login_required
def delete_goal(goal_id: int):
    db = get_db()
    user_id = g.user["id"]

    row = db.execute(
        "SELECT id, name FROM savings_goals WHERE id = ? AND user_id = ?",
        (goal_id, user_id),
    ).fetchone()
    if row is None:
        flash("Savings goal not found.", "error")
        return redirect(url_for("savings.index"))

    db.execute("DELETE FROM savings_goals WHERE id = ? AND user_id = ?", (goal_id, user_id))
    db.commit()
    flash(f"Savings goal \"{row['name']}\" deleted.", "success")
    return redirect(url_for("savings.index"))


@bp.route("/savings/<int:goal_id>/contribute", methods=["POST"])
@login_required
def add_contribution(goal_id: int):
    db = get_db()
    user_id = g.user["id"]

    goal = db.execute(
        "SELECT id, name FROM savings_goals WHERE id = ? AND user_id = ?",
        (goal_id, user_id),
    ).fetchone()
    if goal is None:
        flash("Savings goal not found.", "error")
        return redirect(url_for("savings.index"))

    amount = parse_positive_amount(request.form.get("amount", ""))
    contrib_date = parse_iso_date(request.form.get("contribution_date", ""))
    note = request.form.get("note", "").strip()

    errors = []
    if amount is None:
        errors.append("Contribution amount must be a valid positive number.")
    if contrib_date is None:
        errors.append("Please provide a valid contribution date (YYYY-MM-DD).")
    if len(note) > 200:
        errors.append("Contribution note must be 200 characters or fewer.")

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("savings.index"))

    db.execute(
        """
        INSERT INTO savings_contributions (goal_id, user_id, amount, contribution_date, note)
        VALUES (?, ?, ?, ?, ?)
        """,
        (goal_id, user_id, amount, contrib_date, note),
    )
    db.commit()
    flash(f"Contribution added to \"{goal['name']}\".", "success")
    return redirect(url_for("savings.index"))


@bp.route("/savings/contributions/<int:contrib_id>/delete", methods=["POST"])
@login_required
def delete_contribution(contrib_id: int):
    db = get_db()
    user_id = g.user["id"]

    cursor = db.execute(
        "DELETE FROM savings_contributions WHERE id = ? AND user_id = ?",
        (contrib_id, user_id),
    )
    db.commit()
    if cursor.rowcount == 0:
        flash("Contribution not found.", "error")
    else:
        flash("Contribution removed.", "success")
    return redirect(url_for("savings.index"))


@bp.route("/api/savings/<int:goal_id>", methods=["GET"])
@login_required
def get_goal_api(goal_id: int):
    """Return a single user-owned savings goal for edit modals."""
    db = get_db()
    row = db.execute(
        """
        SELECT id, name, target_amount, target_date, notes
        FROM savings_goals
        WHERE id = ? AND user_id = ?
        """,
        (goal_id, g.user["id"]),
    ).fetchone()
    if row is None:
        return jsonify({"error": "Savings goal not found."}), 404
    return jsonify(dict(row))
