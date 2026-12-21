"""Split Expenses math: exact paise splitting, balances, greedy settlements, and DB queries."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import sqlite3


def _to_paise(amount) -> int:
    """Convert a monetary amount to exact integer paise (hundredths)."""
    dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(dec * 100)


def _from_paise(paise: int) -> float:
    return float((Decimal(paise) / Decimal(100)).quantize(Decimal("0.01")))


def compute_equal_shares(total_amount: float, member_ids: list[int]) -> list[tuple[int, float]]:
    """
    Split total_amount equally across member_ids using integer paise so
    SUM(shares) ALWAYS equals total_amount exactly.
    """
    unique_ids = list(dict.fromkeys(member_ids))
    if not unique_ids:
        raise ValueError("Select at least one participant.")

    total_paise = _to_paise(total_amount)
    n = len(unique_ids)
    base = total_paise // n
    remainder = total_paise % n

    shares = []
    for idx, mid in enumerate(unique_ids):
        amt_paise = base + (1 if idx < remainder else 0)
        shares.append((mid, _from_paise(amt_paise)))
    return shares


def validate_custom_shares(
    total_amount: float,
    valid_member_ids: set[int],
    raw_shares: dict[int, str],
) -> tuple[list[tuple[int, float]] | None, str | None]:
    """
    Validate custom shares so every participant belongs to the group, all shares are >= 0,
    and SUM(shares) equals total_amount down to the exact paisa.
    """
    total_paise = _to_paise(total_amount)
    shares_paise: list[tuple[int, int]] = []
    running = 0

    for mid, raw_val in raw_shares.items():
        if mid not in valid_member_ids:
            return None, "One or more selected participants do not belong to this group."

        text = str(raw_val or "").strip().replace(",", "")
        if not text:
            continue
        try:
            dec = Decimal(text)
        except InvalidOperation:
            return None, "Every custom share must be a valid number."

        if dec.is_nan() or dec.is_infinite() or dec < 0:
            return None, "Custom shares cannot be negative."

        p = _to_paise(dec)
        if p > 0:
            shares_paise.append((mid, p))
            running += p

    if not shares_paise:
        return None, "Enter at least one positive participant share."

    if running != total_paise:
        diff_paise = running - total_paise
        relation = "more" if diff_paise > 0 else "less"
        return (
            None,
            f"Participant shares add up to {_from_paise(running):,.2f}, which is "
            f"{_from_paise(abs(diff_paise)):,.2f} {relation} than the total {_from_paise(total_paise):,.2f}.",
        )

    return [(mid, _from_paise(p)) for mid, p in shares_paise], None


def compute_group_balances(
    members: list[dict],
    expenses: list[dict],
    shares: list[dict],
    settlements: list[dict],
) -> tuple[list[dict], list[dict]]:
    """
    Compute per-member net balances and minimal 'who owes whom' transfer suggestions.
    Positive net = is owed money; negative net = owes money.
    Only settlements with is_settled == 1 affect pending balances.
    """
    paid_map: dict[int, int] = {m["id"]: 0 for m in members}
    owed_map: dict[int, int] = {m["id"]: 0 for m in members}
    settled_out: dict[int, int] = {m["id"]: 0 for m in members}
    settled_in: dict[int, int] = {m["id"]: 0 for m in members}
    name_map: dict[int, str] = {m["id"]: m["name"] for m in members}

    for exp in expenses:
        pid = exp["paid_by_member_id"]
        if pid in paid_map:
            paid_map[pid] += _to_paise(exp["amount"])

    for sh in shares:
        mid = sh["member_id"]
        if mid in owed_map:
            owed_map[mid] += _to_paise(sh["share_amount"])

    for st in settlements:
        if not st["is_settled"]:
            continue
        amt = _to_paise(st["amount"])
        if st["from_member_id"] in settled_out:
            settled_out[st["from_member_id"]] += amt
        if st["to_member_id"] in settled_in:
            settled_in[st["to_member_id"]] += amt

    balances = []
    creditors = []
    debtors = []

    for m in members:
        mid = m["id"]
        net_paise = (paid_map[mid] - owed_map[mid]) + settled_out[mid] - settled_in[mid]
        balances.append(
            {
                "member_id": mid,
                "name": m["name"],
                "contact": m["contact"],
                "total_paid": _from_paise(paid_map[mid]),
                "total_share": _from_paise(owed_map[mid]),
                "settled_out": _from_paise(settled_out[mid]),
                "settled_in": _from_paise(settled_in[mid]),
                "net_balance": _from_paise(net_paise),
            }
        )
        if net_paise > 0:
            creditors.append([mid, net_paise])
        elif net_paise < 0:
            debtors.append([mid, -net_paise])

    # Greedy matching for minimal 'who owes whom' transfers
    creditors.sort(key=lambda x: x[1], reverse=True)
    debtors.sort(key=lambda x: x[1], reverse=True)

    transfers = []
    i = 0
    j = 0
    while i < len(debtors) and j < len(creditors):
        d_id, d_amt = debtors[i]
        c_id, c_amt = creditors[j]
        pay = min(d_amt, c_amt)
        if pay > 0:
            transfers.append(
                {
                    "from_member_id": d_id,
                    "from_name": name_map[d_id],
                    "to_member_id": c_id,
                    "to_name": name_map[c_id],
                    "amount": _from_paise(pay),
                }
            )
        debtors[i][1] -= pay
        creditors[j][1] -= pay
        if debtors[i][1] == 0:
            i += 1
        if creditors[j][1] == 0:
            j += 1

    return balances, transfers


def get_user_groups(db: sqlite3.Connection, user_id: int) -> list[dict]:
    """List all expense groups belonging to the user with member & total counts."""
    rows = db.execute(
        """
        SELECT
            g.id, g.name, g.description, g.created_at,
            (SELECT COUNT(*) FROM group_members m WHERE m.group_id = g.id) AS member_count,
            (SELECT COALESCE(SUM(e.amount), 0) FROM split_expenses e WHERE e.group_id = g.id) AS total_spent
        FROM expense_groups g
        WHERE g.user_id = ?
        ORDER BY g.created_at DESC, g.id DESC
        """,
        (user_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_group_detail(db: sqlite3.Connection, user_id: int, group_id: int) -> dict | None:
    """Return full details, members, expenses, shares, balances, and settlements for one owned group."""
    group = db.execute(
        "SELECT id, name, description, created_at FROM expense_groups WHERE id = ? AND user_id = ?",
        (group_id, user_id),
    ).fetchone()
    if group is None:
        return None

    members = [
        dict(r)
        for r in db.execute(
            "SELECT id, name, contact FROM group_members WHERE group_id = ? AND user_id = ? ORDER BY lower(name) ASC",
            (group_id, user_id),
        ).fetchall()
    ]

    expenses = [
        dict(r)
        for r in db.execute(
            """
            SELECT e.id, e.title, e.amount, e.split_type, e.expense_date, e.notes,
                   e.paid_by_member_id, m.name AS paid_by_name
            FROM split_expenses e
            JOIN group_members m ON m.id = e.paid_by_member_id
            WHERE e.group_id = ? AND e.user_id = ?
            ORDER BY e.expense_date DESC, e.id DESC
            """,
            (group_id, user_id),
        ).fetchall()
    ]

    shares = [
        dict(r)
        for r in db.execute(
            """
            SELECT s.split_expense_id, s.member_id, s.share_amount, m.name AS member_name
            FROM expense_shares s
            JOIN split_expenses e ON e.id = s.split_expense_id
            JOIN group_members m ON m.id = s.member_id
            WHERE e.group_id = ? AND e.user_id = ?
            ORDER BY lower(m.name) ASC
            """,
            (group_id, user_id),
        ).fetchall()
    ]

    shares_by_exp: dict[int, list[dict]] = {}
    for sh in shares:
        shares_by_exp.setdefault(int(sh["split_expense_id"]), []).append(sh)
    for exp in expenses:
        exp["shares"] = shares_by_exp.get(int(exp["id"]), [])

    settlements = [
        dict(r)
        for r in db.execute(
            """
            SELECT s.id, s.from_member_id, s.to_member_id, s.amount, s.settlement_date,
                   s.note, s.is_settled,
                   mf.name AS from_name, mt.name AS to_name
            FROM settlements s
            JOIN group_members mf ON mf.id = s.from_member_id
            JOIN group_members mt ON mt.id = s.to_member_id
            WHERE s.group_id = ? AND s.user_id = ?
            ORDER BY s.settlement_date DESC, s.id DESC
            """,
            (group_id, user_id),
        ).fetchall()
    ]

    balances, transfers = compute_group_balances(members, expenses, shares, settlements)
    total_spent = _from_paise(sum(_to_paise(e["amount"]) for e in expenses))

    return {
        "group": dict(group),
        "members": members,
        "expenses": expenses,
        "settlements": settlements,
        "balances": balances,
        "transfers": transfers,
        "total_spent": total_spent,
        "pending_settlements_count": sum(1 for s in settlements if not s["is_settled"]),
    }


def delete_group_safely(db: sqlite3.Connection, user_id: int, group_id: int) -> bool:
    """Delete a user-owned group and its dependent rows in safe FK order."""
    exists = db.execute(
        "SELECT id FROM expense_groups WHERE id = ? AND user_id = ?",
        (group_id, user_id),
    ).fetchone()
    if exists is None:
        return False

    db.execute(
        "DELETE FROM expense_shares WHERE split_expense_id IN (SELECT id FROM split_expenses WHERE group_id = ? AND user_id = ?)",
        (group_id, user_id),
    )
    db.execute("DELETE FROM split_expenses WHERE group_id = ? AND user_id = ?", (group_id, user_id))
    db.execute("DELETE FROM settlements WHERE group_id = ? AND user_id = ?", (group_id, user_id))
    db.execute("DELETE FROM group_members WHERE group_id = ? AND user_id = ?", (group_id, user_id))
    db.execute("DELETE FROM expense_groups WHERE id = ? AND user_id = ?", (group_id, user_id))
    db.commit()
    return True
