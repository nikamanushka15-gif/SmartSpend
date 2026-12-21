"""In-app notification center queries and deduplicated alert creation."""

import sqlite3


def create_notification(
    db: sqlite3.Connection,
    user_id: int,
    notif_type: str,
    title: str,
    message: str,
    severity: str = "info",
    budget_id: int | None = None,
    period_month: str | None = None,
    dedup_key: str | None = None,
) -> bool:
    """
    Insert a notification if one with the same (user_id, dedup_key) does not already exist.
    Returns True if a new row was inserted, False if skipped as a duplicate.
    """
    cursor = db.execute(
        """
        INSERT OR IGNORE INTO notifications
            (user_id, budget_id, notif_type, title, message, severity, period_month, dedup_key)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, budget_id, notif_type, title, message, severity, period_month, dedup_key),
    )
    return cursor.rowcount > 0


def get_unread_count(db: sqlite3.Connection, user_id: int) -> int:
    """Return the count of unread notifications for the authenticated user."""
    row = db.execute(
        "SELECT COUNT(*) AS cnt FROM notifications WHERE user_id = ? AND is_read = 0",
        (user_id,),
    ).fetchone()
    return int(row["cnt"] if row else 0)


def get_notifications(db: sqlite3.Connection, user_id: int, status: str = "all") -> list[sqlite3.Row]:
    """Fetch notifications belonging strictly to user_id with optional read filter."""
    clauses = ["user_id = ?"]
    params: list = [user_id]

    if status == "unread":
        clauses.append("is_read = 0")
    elif status == "read":
        clauses.append("is_read = 1")

    return db.execute(
        f"""
        SELECT id, budget_id, notif_type, title, message, severity, period_month, is_read, created_at, read_at
        FROM notifications
        WHERE {' AND '.join(clauses)}
        ORDER BY is_read ASC, created_at DESC, id DESC
        """,
        params,
    ).fetchall()


def mark_notification_read(db: sqlite3.Connection, user_id: int, notif_id: int) -> bool:
    """Mark a single user-owned notification as read."""
    cursor = db.execute(
        """
        UPDATE notifications
        SET is_read = 1, read_at = COALESCE(read_at, datetime('now'))
        WHERE id = ? AND user_id = ? AND is_read = 0
        """,
        (notif_id, user_id),
    )
    db.commit()
    return cursor.rowcount > 0


def mark_all_read(db: sqlite3.Connection, user_id: int) -> int:
    """Mark all unread notifications for the user as read."""
    cursor = db.execute(
        """
        UPDATE notifications
        SET is_read = 1, read_at = datetime('now')
        WHERE user_id = ? AND is_read = 0
        """,
        (user_id,),
    )
    db.commit()
    return cursor.rowcount


def delete_notification(db: sqlite3.Connection, user_id: int, notif_id: int) -> bool:
    """Delete a single notification belonging to the user."""
    cursor = db.execute(
        "DELETE FROM notifications WHERE id = ? AND user_id = ?",
        (notif_id, user_id),
    )
    db.commit()
    return cursor.rowcount > 0


def clear_notifications(db: sqlite3.Connection, user_id: int, scope: str = "all") -> int:
    """Clear either all notifications or only read notifications for the user."""
    if scope == "read":
        cursor = db.execute(
            "DELETE FROM notifications WHERE user_id = ? AND is_read = 1",
            (user_id,),
        )
    else:
        cursor = db.execute(
            "DELETE FROM notifications WHERE user_id = ?",
            (user_id,),
        )
    db.commit()
    return cursor.rowcount
