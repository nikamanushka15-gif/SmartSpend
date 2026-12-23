"""Transactions, Income, Expenses, and Custom Categories routes."""

from datetime import date
from decimal import Decimal
import sqlite3

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

from app.constants import PAYMENT_METHODS
from app.db import get_db
from app.security import (
    is_safe_redirect_url,
    login_required,
    parse_iso_date,
    parse_positive_amount,
    validate_hex_color,
)
from app.services.budgets import sync_budget_notifications
from app.services.finance import get_user_categories, query_transactions
from app.services.import_tx import (
    MAX_CSV_BYTES,
    MAX_IMPORT_ROWS,
    mark_duplicates,
    parse_csv_transactions,
    save_confirmed_transactions,
)

bp = Blueprint("transactions", __name__)

CUSTOM_CATEGORY_PALETTE = [
    "#38bdf8",
    "#60a5fa",
    "#818cf8",
    "#2dd4bf",
    "#34d399",
    "#f59e0b",
    "#f472b6",
    "#a78bfa",
    "#fb7185",
    "#fbbf24",
]


def _safe_next(default_endpoint: str) -> str:
    candidate = request.form.get("next", "")
    if is_safe_redirect_url(candidate):
        return candidate
    return url_for(default_endpoint)


def _validate_transaction_form(db: sqlite3.Connection, user_id: int, form) -> tuple[dict | None, list[str]]:
    """Validate incoming transaction form data against strict rules and DB ownership."""
    errors = []

    tx_type = form.get("type", "").strip().lower()
    if tx_type not in ("income", "expense"):
        errors.append("Invalid transaction type.")

    title = form.get("title", "").strip()
    if not title or len(title) > 120:
        errors.append("Title is required and must be 120 characters or fewer.")

    amount = parse_positive_amount(form.get("amount", ""))
    if amount is None:
        errors.append("Amount must be a valid positive number.")

    tx_date = parse_iso_date(form.get("tx_date", ""))
    if tx_date is None:
        errors.append("Please provide a valid date (YYYY-MM-DD).")

    payment_method = form.get("payment_method", "").strip()
    if payment_method not in PAYMENT_METHODS:
        errors.append("Please select a valid payment method.")

    notes = form.get("notes", "").strip()
    if len(notes) > 500:
        errors.append("Notes must be 500 characters or fewer.")

    raw_cat_id = form.get("category_id", "").strip()
    category_row = None
    if not raw_cat_id.isdigit():
        label = "source" if tx_type == "income" else "category"
        errors.append(f"Please select a valid {label}.")
    elif tx_type in ("income", "expense"):
        category_row = db.execute(
            """
            SELECT id, name, kind
            FROM categories
            WHERE id = ? AND kind = ? AND (user_id IS NULL OR user_id = ?)
            """,
            (int(raw_cat_id), tx_type, user_id),
        ).fetchone()
        if category_row is None:
            errors.append("Selected category was not found or is not accessible.")

    if errors:
        return None, errors

    return {
        "type": tx_type,
        "title": title,
        "amount": amount,
        "category_id": category_row["id"],
        "category_name": category_row["name"],
        "tx_date": tx_date,
        "payment_method": payment_method,
        "notes": notes,
    }, []


def _parse_filters(args) -> dict:
    """Extract and sanitize filter query parameters."""
    raw_cat = args.get("category_id", "").strip()
    category_id = int(raw_cat) if raw_cat.isdigit() else None

    date_from = parse_iso_date(args.get("date_from", "")) or ""
    date_to = parse_iso_date(args.get("date_to", "")) or ""

    payment_method = args.get("payment_method", "").strip()
    if payment_method not in PAYMENT_METHODS:
        payment_method = ""

    sort = args.get("sort", "date_desc").strip()
    if sort not in ("date_desc", "date_asc", "amount_desc", "amount_asc", "title_asc"):
        sort = "date_desc"

    tx_type = args.get("type", "").strip().lower()
    if tx_type not in ("income", "expense"):
        tx_type = ""

    return {
        "type": tx_type,
        "q": args.get("q", "").strip()[:100],
        "category_id": category_id,
        "payment_method": payment_method,
        "date_from": date_from,
        "date_to": date_to,
        "sort": sort,
    }


def _sum_transactions(rows, kind: str) -> float:
    total = sum((Decimal(str(r["amount"])) for r in rows if r["type"] == kind), Decimal("0"))
    return float(round(total, 2))


@bp.route("/transactions")
@login_required
def index():
    db = get_db()
    user_id = g.user["id"]
    filters = _parse_filters(request.args)

    rows = query_transactions(
        db,
        user_id=user_id,
        tx_type=filters["type"] or None,
        search=filters["q"],
        category_id=filters["category_id"],
        payment_method=filters["payment_method"],
        date_from=filters["date_from"],
        date_to=filters["date_to"],
        sort=filters["sort"],
    )

    filtered_income = _sum_transactions(rows, "income")
    filtered_expense = _sum_transactions(rows, "expense")
    filtered_net = float(round(Decimal(str(filtered_income)) - Decimal(str(filtered_expense)), 2))

    expense_categories = get_user_categories(db, user_id, kind="expense")
    income_sources = get_user_categories(db, user_id, kind="income")

    return render_template(
        "transactions/index.html",
        active_nav="transactions",
        page_title="Transactions",
        page_subtitle="Search, filter, edit, and manage all income and expense records",
        transactions=rows,
        filters=filters,
        filtered_income=filtered_income,
        filtered_expense=filtered_expense,
        filtered_net=filtered_net,
        expense_categories=expense_categories,
        income_sources=income_sources,
        payment_methods=PAYMENT_METHODS,
        today_iso=date.today().isoformat(),
    )


@bp.route("/income")
@login_required
def income():
    db = get_db()
    user_id = g.user["id"]
    filters = _parse_filters(request.args)
    filters["type"] = "income"

    rows = query_transactions(
        db,
        user_id=user_id,
        tx_type="income",
        search=filters["q"],
        category_id=filters["category_id"],
        payment_method=filters["payment_method"],
        date_from=filters["date_from"],
        date_to=filters["date_to"],
        sort=filters["sort"],
    )

    total_amount = _sum_transactions(rows, "income")
    income_sources = get_user_categories(db, user_id, kind="income")
    expense_categories = get_user_categories(db, user_id, kind="expense")

    return render_template(
        "transactions/income.html",
        active_nav="income",
        page_title="Income",
        page_subtitle="Track salary, pocket money, freelancing, and other income sources",
        transactions=rows,
        filters=filters,
        total_amount=total_amount,
        income_sources=income_sources,
        expense_categories=expense_categories,
        payment_methods=PAYMENT_METHODS,
        today_iso=date.today().isoformat(),
    )


@bp.route("/expenses")
@login_required
def expenses():
    db = get_db()
    user_id = g.user["id"]
    filters = _parse_filters(request.args)
    filters["type"] = "expense"

    rows = query_transactions(
        db,
        user_id=user_id,
        tx_type="expense",
        search=filters["q"],
        category_id=filters["category_id"],
        payment_method=filters["payment_method"],
        date_from=filters["date_from"],
        date_to=filters["date_to"],
        sort=filters["sort"],
    )

    total_amount = _sum_transactions(rows, "expense")
    expense_categories = get_user_categories(db, user_id, kind="expense")
    custom_categories = [c for c in expense_categories if c["user_id"] == user_id]
    income_sources = get_user_categories(db, user_id, kind="income")

    return render_template(
        "transactions/expenses.html",
        active_nav="expenses",
        page_title="Expenses",
        page_subtitle="Log, categorize, filter, and analyze your everyday spending",
        transactions=rows,
        filters=filters,
        total_amount=total_amount,
        expense_categories=expense_categories,
        custom_categories=custom_categories,
        income_sources=income_sources,
        category_palette=CUSTOM_CATEGORY_PALETTE,
        payment_methods=PAYMENT_METHODS,
        today_iso=date.today().isoformat(),
    )


@bp.route("/transactions/add", methods=["POST"])
@login_required
def add_transaction():
    db = get_db()
    user_id = g.user["id"]
    data, errors = _validate_transaction_form(db, user_id, request.form)

    fallback_endpoint = "transactions.index"
    raw_type = request.form.get("type", "").strip().lower()
    if raw_type == "income":
        fallback_endpoint = "transactions.income"
    elif raw_type == "expense":
        fallback_endpoint = "transactions.expenses"

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(_safe_next(fallback_endpoint))

    db.execute(
        """
        INSERT INTO transactions (user_id, category_id, type, title, amount, category_name, tx_date, payment_method, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            data["category_id"],
            data["type"],
            data["title"],
            data["amount"],
            data["category_name"],
            data["tx_date"],
            data["payment_method"],
            data["notes"],
        ),
    )
    db.commit()

    # Evaluate budget thresholds when a new expense is added
    alert_count = 0
    if data["type"] == "expense":
        alert_count = sync_budget_notifications(db, user_id, data["tx_date"][:7])

    kind_label = "Income" if data["type"] == "income" else "Expense"
    msg = f"{kind_label} \"{data['title']}\" added successfully."
    if alert_count:
        msg += f" {alert_count} budget alert{'s' if alert_count != 1 else ''} added to Notifications."
    flash(msg, "success")
    return redirect(_safe_next(fallback_endpoint))


@bp.route("/transactions/<int:tx_id>/edit", methods=["POST"])
@login_required
def edit_transaction(tx_id: int):
    db = get_db()
    user_id = g.user["id"]

    # Strict ownership check: user can only edit their own records
    existing = db.execute(
        "SELECT id, type, tx_date FROM transactions WHERE id = ? AND user_id = ?",
        (tx_id, user_id),
    ).fetchone()
    if existing is None:
        flash("Transaction not found.", "error")
        return redirect(_safe_next("transactions.index"))

    data, errors = _validate_transaction_form(db, user_id, request.form)
    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(_safe_next("transactions.index"))

    db.execute(
        """
        UPDATE transactions
        SET category_id = ?, type = ?, title = ?, amount = ?, category_name = ?,
            tx_date = ?, payment_method = ?, notes = ?, updated_at = datetime('now')
        WHERE id = ? AND user_id = ?
        """,
        (
            data["category_id"],
            data["type"],
            data["title"],
            data["amount"],
            data["category_name"],
            data["tx_date"],
            data["payment_method"],
            data["notes"],
            tx_id,
            user_id,
        ),
    )
    db.commit()

    alert_count = 0
    if existing["type"] == "expense" or data["type"] == "expense":
        periods = {data["tx_date"][:7]}
        if existing["tx_date"]:
            periods.add(existing["tx_date"][:7])
        for period in periods:
            alert_count += sync_budget_notifications(db, user_id, period)

    msg = f"Updated \"{data['title']}\" successfully."
    if alert_count:
        msg += f" {alert_count} budget alert{'s' if alert_count != 1 else ''} added to Notifications."
    flash(msg, "success")
    return redirect(_safe_next("transactions.index"))


@bp.route("/transactions/<int:tx_id>/delete", methods=["POST"])
@login_required
def delete_transaction(tx_id: int):
    db = get_db()
    user_id = g.user["id"]

    cursor = db.execute(
        "DELETE FROM transactions WHERE id = ? AND user_id = ?",
        (tx_id, user_id),
    )
    db.commit()

    if cursor.rowcount == 0:
        flash("Transaction not found.", "error")
    else:
        flash("Transaction deleted.", "success")

    return redirect(_safe_next("transactions.index"))


@bp.route("/categories/add", methods=["POST"])
@login_required
def add_category():
    db = get_db()
    user_id = g.user["id"]

    name = request.form.get("name", "").strip()
    kind = request.form.get("kind", "expense").strip().lower()
    color = validate_hex_color(request.form.get("color", "#38bdf8"))

    fallback = "transactions.income" if kind == "income" else "transactions.expenses"

    if kind not in ("expense", "income"):
        flash("Invalid category type.", "error")
        return redirect(_safe_next(fallback))

    if len(name) < 2 or len(name) > 40:
        flash("Category name must be between 2 and 40 characters.", "error")
        return redirect(_safe_next(fallback))

    # Check both global default and user's existing categories (case-insensitive)
    dup = db.execute(
        """
        SELECT id FROM categories
        WHERE kind = ? AND lower(name) = lower(?) AND (user_id IS NULL OR user_id = ?)
        """,
        (kind, name, user_id),
    ).fetchone()
    if dup is not None:
        flash(f"Category \"{name}\" already exists.", "error")
        return redirect(_safe_next(fallback))

    db.execute(
        """
        INSERT INTO categories (user_id, name, kind, color, is_default)
        VALUES (?, ?, ?, ?, 0)
        """,
        (user_id, name, kind, color),
    )
    db.commit()
    flash(f"Custom category \"{name}\" created.", "success")
    return redirect(_safe_next(fallback))


@bp.route("/categories/<int:category_id>/delete", methods=["POST"])
@login_required
def delete_category(category_id: int):
    db = get_db()
    user_id = g.user["id"]

    # Users may only delete their own custom categories (never global defaults)
    cursor = db.execute(
        "DELETE FROM categories WHERE id = ? AND user_id = ? AND is_default = 0",
        (category_id, user_id),
    )
    db.commit()

    if cursor.rowcount == 0:
        flash("Custom category not found or cannot be deleted.", "error")
    else:
        flash("Custom category deleted. Existing transactions kept their category label.", "info")

    return redirect(_safe_next("transactions.expenses"))


@bp.route("/api/transactions/<int:tx_id>", methods=["GET"])
@login_required
def get_transaction_api(tx_id: int):
    """Return a single transaction belonging to the logged-in user (for edit modals)."""
    db = get_db()
    row = db.execute(
        """
        SELECT id, type, title, amount, category_id, category_name, tx_date, payment_method, notes
        FROM transactions
        WHERE id = ? AND user_id = ?
        """,
        (tx_id, g.user["id"]),
    ).fetchone()

    if row is None:
        return jsonify({"error": "Transaction not found."}), 404

    return jsonify(dict(row))


@bp.route("/transactions/import", methods=["GET"])
@login_required
def import_page():
    """Render the CSV import & client-side UPI screenshot scan page."""
    db = get_db()
    user_id = g.user["id"]
    expense_categories = [dict(c) for c in get_user_categories(db, user_id, kind="expense")]
    income_sources = [dict(c) for c in get_user_categories(db, user_id, kind="income")]
    initial_tab = request.args.get("tab", "upi").strip().lower()
    if initial_tab not in ("upi", "csv"):
        initial_tab = "upi"

    return render_template(
        "transactions/import.html",
        active_nav="transactions",
        page_title="Import & Scan Transactions",
        page_subtitle="Scan UPI screenshots privately in your browser or import a CSV statement",
        expense_categories=expense_categories,
        income_sources=income_sources,
        payment_methods=PAYMENT_METHODS,
        max_import_rows=MAX_IMPORT_ROWS,
        max_csv_kb=MAX_CSV_BYTES // 1024,
        initial_tab=initial_tab,
        today_iso=date.today().isoformat(),
    )


@bp.route("/api/transactions/import/parse-csv", methods=["POST"])
@login_required
def import_parse_csv():
    """Parse an uploaded CSV file into editable preview rows (does NOT save to DB)."""
    db = get_db()
    user_id = g.user["id"]

    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return jsonify({"error": "Please choose a .csv file to upload."}), 400

    filename = uploaded.filename.strip().lower()
    if not filename.endswith(".csv"):
        return jsonify({"error": "Only .csv files are supported."}), 400

    raw_bytes = uploaded.read(MAX_CSV_BYTES + 1)
    if len(raw_bytes) > MAX_CSV_BYTES:
        return jsonify({"error": f"CSV file exceeds the {MAX_CSV_BYTES // 1024} KB limit."}), 400
    if not raw_bytes:
        return jsonify({"error": "The uploaded CSV file is empty."}), 400

    try:
        csv_text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            csv_text = raw_bytes.decode("latin-1")
        except UnicodeDecodeError:
            return jsonify({"error": "Could not decode CSV file. Save it as UTF-8 and try again."}), 400

    categories = [dict(c) for c in get_user_categories(db, user_id)]
    rows, row_errors, fatal_error = parse_csv_transactions(csv_text, categories, max_rows=MAX_IMPORT_ROWS)
    if fatal_error:
        return jsonify({"error": fatal_error}), 400

    annotated = mark_duplicates(db, user_id, rows)
    dup_count = sum(1 for r in annotated if r.get("is_duplicate"))

    return jsonify(
        {
            "rows": annotated,
            "row_errors": row_errors,
            "duplicate_count": dup_count,
        }
    )


@bp.route("/api/transactions/import/check-duplicates", methods=["POST"])
@login_required
def import_check_duplicates():
    """Check candidate rows (e.g. client-side OCR output) against this user's DB."""
    db = get_db()
    user_id = g.user["id"]
    payload = request.get_json(silent=True) or {}
    rows = payload.get("rows")
    if not isinstance(rows, list):
        return jsonify({"error": "Expected a list of rows."}), 400
    if len(rows) > MAX_IMPORT_ROWS:
        return jsonify({"error": f"Maximum {MAX_IMPORT_ROWS} rows can be checked at once."}), 400

    annotated = mark_duplicates(db, user_id, [r for r in rows if isinstance(r, dict)])
    dup_count = sum(1 for r in annotated if r.get("is_duplicate"))
    return jsonify({"rows": annotated, "duplicate_count": dup_count})


@bp.route("/api/transactions/import/confirm", methods=["POST"])
@login_required
def import_confirm():
    """Validate and save user-confirmed rows, skipping duplicates cleanly."""
    db = get_db()
    user_id = g.user["id"]
    payload = request.get_json(silent=True) or {}
    rows = payload.get("rows")
    if not isinstance(rows, list):
        return jsonify({"error": "Expected a list of rows to save."}), 400

    result = save_confirmed_transactions(db, user_id, rows)
    status_code = 200 if result["inserted"] > 0 or result["skipped_duplicates"] > 0 or not result["errors"] else 400
    return jsonify(result), status_code
