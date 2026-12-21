"""Split Expenses routes: groups, members, shared expenses, balances, and settlements."""

from datetime import date
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.db import get_db
from app.security import login_required, parse_iso_date, parse_positive_amount
from app.services.splits import (
    compute_equal_shares,
    delete_group_safely,
    get_group_detail,
    get_user_groups,
    validate_custom_shares,
)

bp = Blueprint("splits", __name__)


@bp.route("/splits")
@login_required
def index():
    db = get_db()
    groups = get_user_groups(db, g.user["id"])
    return render_template(
        "splits/index.html",
        active_nav="splits",
        page_title="Split Expenses",
        page_subtitle="Share group costs fairly, track exact balances, and settle up",
        groups=groups,
    )


@bp.route("/splits/groups/add", methods=["POST"])
@login_required
def add_group():
    db = get_db()
    user_id = g.user["id"]

    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    raw_members = request.form.get("initial_members", "").strip()

    if len(name) < 2 or len(name) > 80:
        flash("Group name must be between 2 and 80 characters.", "error")
        return redirect(url_for("splits.index"))
    if len(description) > 250:
        flash("Description must be 250 characters or fewer.", "error")
        return redirect(url_for("splits.index"))

    cur = db.execute(
        "INSERT INTO expense_groups (user_id, name, description) VALUES (?, ?, ?)",
        (user_id, name, description),
    )
    group_id = cur.lastrowid

    # Optionally seed comma-separated initial participants
    if raw_members:
        seen = set()
        for part in raw_members.split(","):
            m_name = part.strip()
            if 1 <= len(m_name) <= 60 and m_name.lower() not in seen:
                seen.add(m_name.lower())
                db.execute(
                    "INSERT OR IGNORE INTO group_members (group_id, user_id, name) VALUES (?, ?, ?)",
                    (group_id, user_id, m_name),
                )

    db.commit()
    flash(f"Group \"{name}\" created.", "success")
    return redirect(url_for("splits.group_detail", group_id=group_id))


@bp.route("/splits/groups/<int:group_id>")
@login_required
def group_detail(group_id: int):
    db = get_db()
    detail = get_group_detail(db, g.user["id"], group_id)
    if detail is None:
        flash("Group not found.", "error")
        return redirect(url_for("splits.index"))

    return render_template(
        "splits/detail.html",
        active_nav="splits",
        page_title=detail["group"]["name"],
        page_subtitle=detail["group"]["description"] or "Shared expenses, balances, and settlements",
        detail=detail,
        today_iso=date.today().isoformat(),
    )


@bp.route("/splits/groups/<int:group_id>/delete", methods=["POST"])
@login_required
def delete_group(group_id: int):
    db = get_db()
    deleted = delete_group_safely(db, g.user["id"], group_id)
    if not deleted:
        flash("Group not found.", "error")
    else:
        flash("Group deleted successfully.", "success")
    return redirect(url_for("splits.index"))


@bp.route("/splits/groups/<int:group_id>/members/add", methods=["POST"])
@login_required
def add_member(group_id: int):
    db = get_db()
    user_id = g.user["id"]

    grp = db.execute(
        "SELECT id FROM expense_groups WHERE id = ? AND user_id = ?",
        (group_id, user_id),
    ).fetchone()
    if grp is None:
        flash("Group not found.", "error")
        return redirect(url_for("splits.index"))

    name = request.form.get("name", "").strip()
    contact = request.form.get("contact", "").strip()
    if not (1 <= len(name) <= 60):
        flash("Participant name must be between 1 and 60 characters.", "error")
        return redirect(url_for("splits.group_detail", group_id=group_id))
    if len(contact) > 100:
        flash("Contact info must be 100 characters or fewer.", "error")
        return redirect(url_for("splits.group_detail", group_id=group_id))

    dup = db.execute(
        "SELECT id FROM group_members WHERE group_id = ? AND lower(name) = lower(?)",
        (group_id, name),
    ).fetchone()
    if dup is not None:
        flash(f"\"{name}\" is already in this group.", "error")
        return redirect(url_for("splits.group_detail", group_id=group_id))

    db.execute(
        "INSERT INTO group_members (group_id, user_id, name, contact) VALUES (?, ?, ?, ?)",
        (group_id, user_id, name, contact),
    )
    db.commit()
    flash(f"Added participant \"{name}\".", "success")
    return redirect(url_for("splits.group_detail", group_id=group_id))


@bp.route("/splits/groups/<int:group_id>/members/<int:member_id>/delete", methods=["POST"])
@login_required
def delete_member(group_id: int, member_id: int):
    db = get_db()
    user_id = g.user["id"]

    member = db.execute(
        "SELECT id, name FROM group_members WHERE id = ? AND group_id = ? AND user_id = ?",
        (member_id, group_id, user_id),
    ).fetchone()
    if member is None:
        flash("Participant not found.", "error")
        return redirect(url_for("splits.group_detail", group_id=group_id))

    used = (
        db.execute("SELECT 1 FROM split_expenses WHERE paid_by_member_id = ?", (member_id,)).fetchone()
        or db.execute("SELECT 1 FROM expense_shares WHERE member_id = ?", (member_id,)).fetchone()
        or db.execute(
            "SELECT 1 FROM settlements WHERE from_member_id = ? OR to_member_id = ?",
            (member_id, member_id),
        ).fetchone()
    )
    if used is not None:
        flash(
            f"Cannot remove \"{member['name']}\" because they are linked to existing expenses or settlements.",
            "error",
        )
        return redirect(url_for("splits.group_detail", group_id=group_id))

    db.execute("DELETE FROM group_members WHERE id = ? AND user_id = ?", (member_id, user_id))
    db.commit()
    flash(f"Removed participant \"{member['name']}\".", "success")
    return redirect(url_for("splits.group_detail", group_id=group_id))


@bp.route("/splits/groups/<int:group_id>/expenses/add", methods=["POST"])
@login_required
def add_expense(group_id: int):
    db = get_db()
    user_id = g.user["id"]

    grp = db.execute(
        "SELECT id FROM expense_groups WHERE id = ? AND user_id = ?",
        (group_id, user_id),
    ).fetchone()
    if grp is None:
        flash("Group not found.", "error")
        return redirect(url_for("splits.index"))

    members = db.execute(
        "SELECT id, name FROM group_members WHERE group_id = ? AND user_id = ?",
        (group_id, user_id),
    ).fetchall()
    valid_ids = {int(m["id"]) for m in members}

    title = request.form.get("title", "").strip()
    amount = parse_positive_amount(request.form.get("amount", ""))
    expense_date = parse_iso_date(request.form.get("expense_date", ""))
    split_type = request.form.get("split_type", "equal").strip().lower()
    raw_payer = request.form.get("paid_by_member_id", "").strip()
    notes = request.form.get("notes", "").strip()

    errors = []
    if len(title) < 2 or len(title) > 120:
        errors.append("Title must be between 2 and 120 characters.")
    if amount is None:
        errors.append("Amount must be a valid positive number.")
    if expense_date is None:
        errors.append("Please provide a valid expense date (YYYY-MM-DD).")
    if split_type not in ("equal", "custom"):
        errors.append("Invalid split type.")
    if not raw_payer.isdigit() or int(raw_payer) not in valid_ids:
        errors.append("Please select who paid from this group's participants.")
    if len(notes) > 300:
        errors.append("Notes must be 300 characters or fewer.")

    computed_shares = None
    if not errors:
        if split_type == "equal":
            selected = [int(x) for x in request.form.getlist("equal_members") if x.isdigit() and int(x) in valid_ids]
            if not selected:
                errors.append("Select at least one participant to split equally.")
            else:
                computed_shares = compute_equal_shares(amount, selected)
        else:
            raw_shares = {}
            for mid in valid_ids:
                val = request.form.get(f"custom_share_{mid}", "")
                raw_shares[mid] = val
            computed_shares, share_err = validate_custom_shares(amount, valid_ids, raw_shares)
            if share_err:
                errors.append(share_err)

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("splits.group_detail", group_id=group_id))

    cur = db.execute(
        """
        INSERT INTO split_expenses
            (group_id, user_id, paid_by_member_id, title, amount, split_type, expense_date, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (group_id, user_id, int(raw_payer), title, amount, split_type, expense_date, notes),
    )
    split_expense_id = cur.lastrowid

    for mid, share_amt in computed_shares:
        db.execute(
            "INSERT INTO expense_shares (split_expense_id, member_id, share_amount) VALUES (?, ?, ?)",
            (split_expense_id, mid, share_amt),
        )

    db.commit()
    flash(f"Shared expense \"{title}\" added.", "success")
    return redirect(url_for("splits.group_detail", group_id=group_id))


@bp.route("/splits/groups/<int:group_id>/expenses/<int:expense_id>/delete", methods=["POST"])
@login_required
def delete_expense(group_id: int, expense_id: int):
    db = get_db()
    cursor = db.execute(
        "DELETE FROM split_expenses WHERE id = ? AND group_id = ? AND user_id = ?",
        (expense_id, group_id, g.user["id"]),
    )
    db.commit()
    if cursor.rowcount == 0:
        flash("Shared expense not found.", "error")
    else:
        flash("Shared expense deleted and balances updated.", "success")
    return redirect(url_for("splits.group_detail", group_id=group_id))


@bp.route("/splits/groups/<int:group_id>/settlements/add", methods=["POST"])
@login_required
def add_settlement(group_id: int):
    db = get_db()
    user_id = g.user["id"]

    grp = db.execute(
        "SELECT id FROM expense_groups WHERE id = ? AND user_id = ?",
        (group_id, user_id),
    ).fetchone()
    if grp is None:
        flash("Group not found.", "error")
        return redirect(url_for("splits.index"))

    valid_ids = {
        int(r["id"])
        for r in db.execute(
            "SELECT id FROM group_members WHERE group_id = ? AND user_id = ?",
            (group_id, user_id),
        ).fetchall()
    }

    raw_from = request.form.get("from_member_id", "").strip()
    raw_to = request.form.get("to_member_id", "").strip()
    amount = parse_positive_amount(request.form.get("amount", ""))
    settlement_date = parse_iso_date(request.form.get("settlement_date", ""))
    note = request.form.get("note", "").strip()
    is_settled = 1 if request.form.get("is_settled") == "on" else 0

    errors = []
    if not raw_from.isdigit() or int(raw_from) not in valid_ids:
        errors.append("Select a valid payer for the settlement.")
    if not raw_to.isdigit() or int(raw_to) not in valid_ids:
        errors.append("Select a valid recipient for the settlement.")
    if raw_from.isdigit() and raw_to.isdigit() and int(raw_from) == int(raw_to):
        errors.append("Payer and recipient must be different participants.")
    if amount is None:
        errors.append("Settlement amount must be a valid positive number.")
    if settlement_date is None:
        errors.append("Please provide a valid settlement date (YYYY-MM-DD).")
    if len(note) > 200:
        errors.append("Note must be 200 characters or fewer.")

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("splits.group_detail", group_id=group_id))

    db.execute(
        """
        INSERT INTO settlements
            (group_id, user_id, from_member_id, to_member_id, amount, settlement_date, note, is_settled)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (group_id, user_id, int(raw_from), int(raw_to), amount, settlement_date, note, is_settled),
    )
    db.commit()
    status_label = "settled" if is_settled else "pending"
    flash(f"Settlement recorded as {status_label}.", "success")
    return redirect(url_for("splits.group_detail", group_id=group_id))


@bp.route("/splits/groups/<int:group_id>/settlements/<int:settlement_id>/toggle", methods=["POST"])
@login_required
def toggle_settlement(group_id: int, settlement_id: int):
    db = get_db()
    user_id = g.user["id"]
    row = db.execute(
        "SELECT id, is_settled FROM settlements WHERE id = ? AND group_id = ? AND user_id = ?",
        (settlement_id, group_id, user_id),
    ).fetchone()
    if row is None:
        flash("Settlement not found.", "error")
        return redirect(url_for("splits.group_detail", group_id=group_id))

    new_val = 0 if row["is_settled"] else 1
    db.execute(
        "UPDATE settlements SET is_settled = ? WHERE id = ? AND user_id = ?",
        (new_val, settlement_id, user_id),
    )
    db.commit()
    flash("Settlement marked as settled." if new_val else "Settlement marked as pending.", "success")
    return redirect(url_for("splits.group_detail", group_id=group_id))


@bp.route("/splits/groups/<int:group_id>/settlements/<int:settlement_id>/delete", methods=["POST"])
@login_required
def delete_settlement(group_id: int, settlement_id: int):
    db = get_db()
    cursor = db.execute(
        "DELETE FROM settlements WHERE id = ? AND group_id = ? AND user_id = ?",
        (settlement_id, group_id, g.user["id"]),
    )
    db.commit()
    if cursor.rowcount == 0:
        flash("Settlement not found.", "error")
    else:
        flash("Settlement deleted.", "success")
    return redirect(url_for("splits.group_detail", group_id=group_id))
