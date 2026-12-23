"""Savings Goals and Contributions calculations scoped strictly to a user."""

from datetime import date
from decimal import Decimal, ROUND_CEILING
import math
import sqlite3


def _to_dec(value) -> Decimal:
    return Decimal(str(value or 0))


def compute_monthly_amount_needed(
    remaining_amount: Decimal | float,
    target_date_str: str | None,
    completed: bool,
    ref_date: date | None = None,
) -> dict:
    """Calculate the monthly saving required to reach a goal by its target date.

    Uses days_left / 30.4375 rounded up to whole months (minimum 1) and rounds the
    monthly amount UP to 2 decimals (ROUND_CEILING) so saving that figure meets the goal.
    """
    remaining_dec = max(Decimal("0"), _to_dec(remaining_amount))
    if completed or remaining_dec == Decimal("0"):
        return {
            "monthly_amount_needed": 0.0,
            "months_left": 0,
            "days_left": 0,
            "deadline_status": "completed",
        }

    raw_date = (target_date_str or "").strip()
    if not raw_date:
        return {
            "monthly_amount_needed": None,
            "months_left": None,
            "days_left": None,
            "deadline_status": "no_deadline",
        }

    try:
        target = date.fromisoformat(raw_date[:10])
    except ValueError:
        return {
            "monthly_amount_needed": None,
            "months_left": None,
            "days_left": None,
            "deadline_status": "no_deadline",
        }

    today = ref_date or date.today()
    days_left = (target - today).days

    if days_left < 0:
        return {
            "monthly_amount_needed": float(round(remaining_dec, 2)),
            "months_left": 0,
            "days_left": days_left,
            "deadline_status": "overdue",
        }

    if days_left == 0:
        return {
            "monthly_amount_needed": float(round(remaining_dec, 2)),
            "months_left": 1,
            "days_left": 0,
            "deadline_status": "due_today",
        }

    months_left = max(1, math.ceil(days_left / 30.4375))
    monthly_needed = (remaining_dec / Decimal(months_left)).quantize(
        Decimal("0.01"), rounding=ROUND_CEILING
    )
    deadline_status = "due_soon" if months_left == 1 else "on_track"

    return {
        "monthly_amount_needed": float(monthly_needed),
        "months_left": months_left,
        "days_left": days_left,
        "deadline_status": deadline_status,
    }


def get_savings_goals_with_progress(
    db: sqlite3.Connection,
    user_id: int,
    ref_date: date | None = None,
) -> list[dict]:
    """Fetch all savings goals for the user with exact saved, remaining, percentage, and contributions."""
    goals = db.execute(
        """
        SELECT id, user_id, name, target_amount, target_date, notes, created_at, updated_at
        FROM savings_goals
        WHERE user_id = ?
        ORDER BY created_at DESC, id DESC
        """,
        (user_id,),
    ).fetchall()

    if not goals:
        return []

    contrib_rows = db.execute(
        """
        SELECT id, goal_id, amount, contribution_date, note, created_at
        FROM savings_contributions
        WHERE user_id = ?
        ORDER BY contribution_date DESC, id DESC
        """,
        (user_id,),
    ).fetchall()

    contribs_by_goal: dict[int, list[dict]] = {}
    totals_by_goal: dict[int, Decimal] = {}
    for row in contrib_rows:
        gid = int(row["goal_id"])
        amt = _to_dec(row["amount"])
        totals_by_goal[gid] = totals_by_goal.get(gid, Decimal("0")) + amt
        contribs_by_goal.setdefault(gid, []).append(
            {
                "id": int(row["id"]),
                "goal_id": gid,
                "amount": float(round(amt, 2)),
                "contribution_date": row["contribution_date"],
                "note": row["note"],
            }
        )

    result: list[dict] = []
    for g in goals:
        gid = int(g["id"])
        target_dec = _to_dec(g["target_amount"])
        saved_dec = totals_by_goal.get(gid, Decimal("0"))
        remaining_dec = max(Decimal("0"), target_dec - saved_dec)
        pct = float(round((saved_dec / target_dec) * Decimal("100"), 1)) if target_dec > 0 else 0.0
        completed = saved_dec >= target_dec
        pace = compute_monthly_amount_needed(
            remaining_dec,
            g["target_date"],
            completed=completed,
            ref_date=ref_date,
        )

        result.append(
            {
                "id": gid,
                "name": g["name"],
                "target_amount": float(round(target_dec, 2)),
                "saved_amount": float(round(saved_dec, 2)),
                "remaining_amount": float(round(remaining_dec, 2)),
                "over_saved": float(round(max(Decimal("0"), saved_dec - target_dec), 2)),
                "percentage": pct,
                "bar_percentage": min(100.0, max(0.0, pct)),
                "target_date": g["target_date"] or "",
                "notes": g["notes"] or "",
                "completed": completed,
                "status": "completed" if completed else "active",
                "monthly_amount_needed": pace["monthly_amount_needed"],
                "months_left": pace["months_left"],
                "days_left": pace["days_left"],
                "deadline_status": pace["deadline_status"],
                "contributions": contribs_by_goal.get(gid, []),
                "contributions_count": len(contribs_by_goal.get(gid, [])),
            }
        )

    return result


def get_savings_summary(goals: list[dict]) -> dict:
    """Compute overall totals across all of a user's savings goals."""
    total_target = sum((_to_dec(g["target_amount"]) for g in goals), Decimal("0"))
    total_saved = sum((_to_dec(g["saved_amount"]) for g in goals), Decimal("0"))
    total_remaining = sum((_to_dec(g["remaining_amount"]) for g in goals), Decimal("0"))
    pct = float(round((total_saved / total_target) * Decimal("100"), 1)) if total_target > 0 else 0.0

    return {
        "count": len(goals),
        "completed_count": sum(1 for g in goals if g["completed"]),
        "active_count": sum(1 for g in goals if not g["completed"]),
        "total_target": float(round(total_target, 2)),
        "total_saved": float(round(total_saved, 2)),
        "total_remaining": float(round(total_remaining, 2)),
        "overall_percentage": pct,
    }
