"""Budgets routes: monthly overall and category-wise budget management."""

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

from app.constants import CURRENCY_SYMBOLS
from app.db import get_db
from app.security import login_required, parse_positive_amount
from app.services.budgets import (
    adjacent_months,
    compute_pocket_money,
    current_period_month,
    evaluate_purchase_impact,
    get_budget_summary,
    get_budgets_with_progress,
    month_bounds_from_period,
    sync_budget_notifications,
    validate_period_month,
)
from app.services.finance import get_user_categories

bp = Blueprint("budgets", __name__)


def _validate_budget_form(db, user_id: int, form, exclude_budget_id: int | None = None):
    """Validate incoming budget form fields and enforce user ownership & uniqueness."""
    errors = []

    period_month = validate_period_month(form.get("period_month", ""))
    if period_month is None:
        errors.append("Please select a valid budget month (YYYY-MM).")

    amount = parse_positive_amount(form.get("amount", ""))
    if amount is None:
        errors.append("Budget amount must be a valid positive number.")

    raw_cat_id = form.get("category_id", "").strip()
    category_id = None
    category_name = "All Expenses"

    if raw_cat_id:
        if not raw_cat_id.isdigit():
            errors.append("Invalid category selection.")
        else:
            cat = db.execute(
                """
                SELECT id, name FROM categories
                WHERE id = ? AND kind = 'expense' AND (user_id IS NULL OR user_id = ?)
                """,
                (int(raw_cat_id), user_id),
            ).fetchone()
            if cat is None:
                errors.append("Selected expense category was not found or is not accessible.")
            else:
                category_id = int(cat["id"])
                category_name = cat["name"]

    name = form.get("name", "").strip()
    if not name:
        name = "Monthly Overall Budget" if category_id is None else f"{category_name} Budget"
    elif len(name) > 80:
        errors.append("Budget name must be 80 characters or fewer.")

    if not errors:
        dup_sql = """
            SELECT id FROM budgets
            WHERE user_id = ? AND period_month = ? AND COALESCE(category_id, 0) = ?
        """
        params = [user_id, period_month, category_id or 0]
        if exclude_budget_id is not None:
            dup_sql += " AND id != ?"
            params.append(exclude_budget_id)

        existing = db.execute(dup_sql, params).fetchone()
        if existing is not None:
            scope = "overall monthly" if category_id is None else category_name
            errors.append(f"You already have a {scope} budget for {period_month}. Edit it instead.")

    if errors:
        return None, errors

    return {
        "name": name,
        "period_month": period_month,
        "category_id": category_id,
        "amount": amount,
    }, []


@bp.route("/budgets")
@login_required
def index():
    db = get_db()
    user_id = g.user["id"]

    period_month = validate_period_month(request.args.get("month", "")) or current_period_month()
    prev_month, next_month = adjacent_months(period_month)
    _, _, period_label = month_bounds_from_period(period_month)

    budgets = get_budgets_with_progress(db, user_id, period_month)
    summary = get_budget_summary(budgets)
    pocket_money = compute_pocket_money(budgets, period_month=period_month)
    expense_categories = get_user_categories(db, user_id, kind="expense")

    return render_template(
        "budgets/index.html",
        active_nav="budgets",
        page_title="Budgets",
        page_subtitle=f"Monthly and category-wise spending limits for {period_label}",
        period_month=period_month,
        period_label=period_label,
        prev_month=prev_month,
        next_month=next_month,
        current_month=current_period_month(),
        budgets=budgets,
        summary=summary,
        pocket_money=pocket_money,
        expense_categories=expense_categories,
    )


@bp.route("/budgets/add", methods=["POST"])
@login_required
def add_budget():
    db = get_db()
    user_id = g.user["id"]

    data, errors = _validate_budget_form(db, user_id, request.form)
    target_month = validate_period_month(request.form.get("period_month", "")) or current_period_month()

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("budgets.index", month=target_month))

    db.execute(
        """
        INSERT INTO budgets (user_id, category_id, name, period_month, amount)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_id, data["category_id"], data["name"], data["period_month"], data["amount"]),
    )
    db.commit()

    # Check if existing expenses already hit 80% or exceeded this new budget
    new_alerts = sync_budget_notifications(db, user_id, data["period_month"])
    msg = f"Budget \"{data['name']}\" created."
    if new_alerts:
        msg += f" {new_alerts} alert notification{'s' if new_alerts != 1 else ''} added to your Notification Center."
    flash(msg, "success")
    return redirect(url_for("budgets.index", month=data["period_month"]))


@bp.route("/budgets/<int:budget_id>/edit", methods=["POST"])
@login_required
def edit_budget(budget_id: int):
    db = get_db()
    user_id = g.user["id"]

    existing = db.execute(
        "SELECT id, period_month FROM budgets WHERE id = ? AND user_id = ?",
        (budget_id, user_id),
    ).fetchone()
    if existing is None:
        flash("Budget not found.", "error")
        return redirect(url_for("budgets.index"))

    data, errors = _validate_budget_form(db, user_id, request.form, exclude_budget_id=budget_id)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("budgets.index", month=existing["period_month"]))

    db.execute(
        """
        UPDATE budgets
        SET name = ?, category_id = ?, period_month = ?, amount = ?, updated_at = datetime('now')
        WHERE id = ? AND user_id = ?
        """,
        (data["name"], data["category_id"], data["period_month"], data["amount"], budget_id, user_id),
    )
    db.commit()

    sync_budget_notifications(db, user_id, data["period_month"])
    flash(f"Budget \"{data['name']}\" updated.", "success")
    return redirect(url_for("budgets.index", month=data["period_month"]))


@bp.route("/budgets/<int:budget_id>/delete", methods=["POST"])
@login_required
def delete_budget(budget_id: int):
    db = get_db()
    user_id = g.user["id"]

    row = db.execute(
        "SELECT id, period_month, name FROM budgets WHERE id = ? AND user_id = ?",
        (budget_id, user_id),
    ).fetchone()
    if row is None:
        flash("Budget not found.", "error")
        return redirect(url_for("budgets.index"))

    db.execute("DELETE FROM budgets WHERE id = ? AND user_id = ?", (budget_id, user_id))
    db.commit()
    flash(f"Budget \"{row['name']}\" deleted.", "success")
    return redirect(url_for("budgets.index", month=row["period_month"]))


@bp.route("/api/budgets/<int:budget_id>", methods=["GET"])
@login_required
def get_budget_api(budget_id: int):
    """Return a single user-owned budget record for edit modals."""
    db = get_db()
    row = db.execute(
        """
        SELECT id, name, category_id, period_month, amount
        FROM budgets
        WHERE id = ? AND user_id = ?
        """,
        (budget_id, g.user["id"]),
    ).fetchone()
    if row is None:
        return jsonify({"error": "Budget not found."}), 404
    return jsonify(dict(row))


@bp.route("/api/budgets/can-i-buy", methods=["POST"])
@login_required
def can_i_buy_api():
    """Simulate the effect of a prospective purchase on category & overall budgets."""
    payload = request.get_json(silent=True) or request.form
    price = parse_positive_amount(payload.get("price", ""))
    if price is None:
        return jsonify({"ok": False, "error": "Enter a valid positive price."}), 400

    period_month = validate_period_month(str(payload.get("period_month") or "")) or current_period_month()
    raw_cat_id = str(payload.get("category_id") or "").strip()
    category_id = None
    db = get_db()
    user_id = g.user["id"]

    if raw_cat_id:
        if not raw_cat_id.isdigit():
            return jsonify({"ok": False, "error": "Invalid category selection."}), 400
        cat = db.execute(
            "SELECT id FROM categories WHERE id = ? AND kind = 'expense' AND (user_id IS NULL OR user_id = ?)",
            (int(raw_cat_id), user_id),
        ).fetchone()
        if cat is None:
            return jsonify({"ok": False, "error": "Selected category was not found or is not accessible."}), 404
        category_id = int(cat["id"])

    result = evaluate_purchase_impact(
        db,
        user_id=user_id,
        price=price,
        category_id=category_id,
        period_month=period_month,
    )
    result["currency_symbol"] = CURRENCY_SYMBOLS.get(g.user_settings["currency"], "₹")
    return jsonify(result)
