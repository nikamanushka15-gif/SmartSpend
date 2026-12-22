"""Recurring Expenses scheduling, duplicate-safe occurrence generation, and reminders."""

import calendar
from datetime import date, datetime, timedelta
import sqlite3

from flask import current_app, has_app_context

from app.constants import CURRENCY_SYMBOLS, DEFAULT_CURRENCY
from app.services.budgets import sync_budget_notifications
from app.services.notifications import create_notification
from app.services.whatsapp import send_user_whatsapp_alert

FREQUENCIES = [
    ("daily", "Daily"),
    ("weekly", "Weekly"),
    ("monthly", "Monthly"),
    ("yearly", "Yearly"),
]
ALLOWED_FREQUENCIES = {code for code, _ in FREQUENCIES}
ALLOWED_STATUSES = {"active", "paused", "cancelled"}


def advance_due_date(current_iso: str, frequency: str, anchor_day: int, anchor_month: int | None = None) -> str:
    """
    Advance a due date by one frequency interval with reliable month-end and leap-year handling.
    anchor_day preserves the original billing day (e.g. Jan 31 -> Feb 28 -> Mar 31).
    """
    dt = datetime.strptime(current_iso, "%Y-%m-%d").date()
    if frequency == "daily":
        return (dt + timedelta(days=1)).isoformat()
    if frequency == "weekly":
        return (dt + timedelta(days=7)).isoformat()
    if frequency == "monthly":
        year = dt.year + (1 if dt.month == 12 else 0)
        month = 1 if dt.month == 12 else dt.month + 1
        last_day = calendar.monthrange(year, month)[1]
        return date(year, month, min(anchor_day, last_day)).isoformat()
    if frequency == "yearly":
        year = dt.year + 1
        month = anchor_month or dt.month
        last_day = calendar.monthrange(year, month)[1]
        return date(year, month, min(anchor_day, last_day)).isoformat()
    raise ValueError(f"Unsupported frequency: {frequency}")


def _get_currency_symbol(db: sqlite3.Connection, user_id: int) -> str:
    row = db.execute("SELECT currency FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
    code = row["currency"] if row else DEFAULT_CURRENCY
    return CURRENCY_SYMBOLS.get(code, "₹")


def process_due_recurring(
    db: sqlite3.Connection,
    user_id: int,
    as_of_date: date | None = None,
    max_per_schedule: int = 24,
) -> dict:
    """
    Generate due expense transactions for active recurring schedules without ever
    creating the same occurrence twice, and emit upcoming payment reminders.

    Returns counts: {'generated': int, 'reminders': int, 'skipped_cap': bool}.
    """
    today = as_of_date or date.today()
    today_iso = today.isoformat()
    symbol = _get_currency_symbol(db, user_id)

    schedules = db.execute(
        """
        SELECT id, user_id, category_id, title, amount, category_name, payment_method,
               frequency, start_date, next_due_date, anchor_day, reminder_days_before,
               status, notes
        FROM recurring_expenses
        WHERE user_id = ? AND status = 'active'
        ORDER BY next_due_date ASC, id ASC
        """,
        (user_id,),
    ).fetchall()

    generated = 0
    reminders = 0
    skipped_cap = False
    affected_months: set[str] = set()

    for sched in schedules:
        rec_id = int(sched["id"])
        next_due = sched["next_due_date"]
        start_dt = datetime.strptime(sched["start_date"], "%Y-%m-%d").date()
        anchor_day = int(sched["anchor_day"])
        anchor_month = start_dt.month

        iterations = 0
        while next_due <= today_iso and iterations < max_per_schedule:
            iterations += 1
            # Reserve occurrence FIRST using UNIQUE(recurring_id, due_date) so duplicates are impossible
            occ_cursor = db.execute(
                """
                INSERT OR IGNORE INTO recurring_occurrences
                    (recurring_id, user_id, due_date, transaction_id, amount)
                VALUES (?, ?, ?, NULL, ?)
                """,
                (rec_id, user_id, next_due, sched["amount"]),
            )

            if occ_cursor.rowcount == 1:
                occ_id = occ_cursor.lastrowid
                note = f"Auto-generated from recurring schedule ({sched['frequency']})"
                if sched["notes"]:
                    note = f"{sched['notes']} · {note}"

                tx_cursor = db.execute(
                    """
                    INSERT INTO transactions
                        (user_id, category_id, type, title, amount, category_name, tx_date, payment_method, notes)
                    VALUES (?, ?, 'expense', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        sched["category_id"],
                        sched["title"],
                        sched["amount"],
                        sched["category_name"],
                        next_due,
                        sched["payment_method"],
                        note[:500],
                    ),
                )
                tx_id = tx_cursor.lastrowid
                db.execute(
                    "UPDATE recurring_occurrences SET transaction_id = ? WHERE id = ?",
                    (tx_id, occ_id),
                )
                generated += 1
                affected_months.add(next_due[:7])

            next_due = advance_due_date(next_due, sched["frequency"], anchor_day, anchor_month)

        if next_due <= today_iso:
            skipped_cap = True

        if next_due != sched["next_due_date"]:
            db.execute(
                """
                UPDATE recurring_expenses
                SET next_due_date = ?, updated_at = datetime('now')
                WHERE id = ? AND user_id = ?
                """,
                (next_due, rec_id, user_id),
            )

        # Upcoming reminder notification (deduplicated per schedule + due date)
        days_until = (datetime.strptime(next_due, "%Y-%m-%d").date() - today).days
        rem_window = int(sched["reminder_days_before"])
        if 0 <= days_until <= rem_window:
            when_text = "today" if days_until == 0 else ("tomorrow" if days_until == 1 else f"in {days_until} days")
            severity = "warning" if days_until <= 1 else "info"
            dedup_key = f"recurring_reminder:{rec_id}:{next_due}"
            inserted = create_notification(
                db,
                user_id=user_id,
                notif_type="system",
                severity=severity,
                period_month=next_due[:7],
                dedup_key=dedup_key,
                title=f"Upcoming Recurring Expense: {sched['title']}",
                message=(
                    f"{sched['title']} ({symbol}{sched['amount']:,.2f}, {sched['frequency']}) "
                    f"is due {when_text} on {next_due}."
                ),
            )
            if inserted:
                reminders += 1
                if has_app_context():
                    try:
                        template_name = str(
                            current_app.config.get("WHATSAPP_TEMPLATE_RECURRING_REMINDER")
                            or "smartspend_recurring_reminder"
                        ).strip()
                        send_user_whatsapp_alert(
                            db,
                            user_id=user_id,
                            alert_type="recurring_reminder",
                            template_name=template_name,
                            body_params=[
                                sched["title"],
                                f"{symbol}{sched['amount']:,.2f}",
                                next_due,
                                when_text,
                            ],
                            dedup_key=f"wa:{dedup_key}",
                            config=current_app.config,
                        )
                    except Exception:
                        pass

    if generated or reminders or skipped_cap:
        db.commit()

    # Keep budget alerts in sync for any month that gained generated expenses
    for ym in affected_months:
        sync_budget_notifications(db, user_id, ym, currency_symbol=symbol)

    return {"generated": generated, "reminders": reminders, "skipped_cap": skipped_cap}


def get_recurring_with_history(db: sqlite3.Connection, user_id: int) -> list[dict]:
    """Return all recurring schedules for the user along with recent occurrences and due status."""
    today = date.today()
    rows = db.execute(
        """
        SELECT r.id, r.category_id, r.title, r.amount, r.category_name, r.payment_method,
               r.frequency, r.start_date, r.next_due_date, r.anchor_day,
               r.reminder_days_before, r.status, r.notes,
               COALESCE(c.color, '#94a3b8') AS category_color
        FROM recurring_expenses r
        LEFT JOIN categories c ON c.id = r.category_id
        WHERE r.user_id = ?
        ORDER BY
            CASE r.status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
            r.next_due_date ASC, r.id DESC
        """,
        (user_id,),
    ).fetchall()

    if not rows:
        return []

    occ_rows = db.execute(
        """
        SELECT id, recurring_id, due_date, transaction_id, amount, processed_at
        FROM recurring_occurrences
        WHERE user_id = ?
        ORDER BY due_date DESC, id DESC
        """,
        (user_id,),
    ).fetchall()

    occ_by_rec: dict[int, list[dict]] = {}
    for o in occ_rows:
        occ_by_rec.setdefault(int(o["recurring_id"]), []).append(dict(o))

    result = []
    for r in rows:
        rid = int(r["id"])
        due_dt = datetime.strptime(r["next_due_date"], "%Y-%m-%d").date()
        days_until = (due_dt - today).days
        is_upcoming = r["status"] == "active" and 0 <= days_until <= int(r["reminder_days_before"])
        occurrences = occ_by_rec.get(rid, [])
        result.append(
            {
                **dict(r),
                "days_until": days_until,
                "is_upcoming": is_upcoming,
                "occurrences": occurrences,
                "occurrence_count": len(occurrences),
            }
        )
    return result
