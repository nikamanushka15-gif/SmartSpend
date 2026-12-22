"""SMTP password reset email service with SHA-256 hashed, one-time expiring tokens."""

from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib
import logging
import secrets
import smtplib
import sqlite3

from werkzeug.security import generate_password_hash

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_smtp_configured(config: dict) -> bool:
    """Return True only when minimum SMTP host and sender address are configured."""
    host = (config.get("SMTP_HOST") or "").strip()
    sender = (config.get("SMTP_FROM_EMAIL") or "").strip()
    return bool(host and sender)


def hash_reset_token(raw_token: str) -> str:
    """Hash a high-entropy reset token with SHA-256 so raw tokens are never stored."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_password_reset_token(db: sqlite3.Connection, user_id: int, expiry_minutes: int = 30) -> str:
    """
    Create a cryptographically random one-time token for password reset.
    Invalidates any previous unused tokens for the same user.
    """
    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_reset_token(raw_token)
    mins = max(5, min(int(expiry_minutes), 120))
    expires_at = (_utcnow() + timedelta(minutes=mins)).isoformat()

    # Invalidate older unused tokens for this user
    db.execute(
        """
        UPDATE password_reset_tokens
        SET used_at = datetime('now')
        WHERE user_id = ? AND used_at IS NULL
        """,
        (user_id,),
    )
    db.execute(
        """
        INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
        VALUES (?, ?, ?)
        """,
        (user_id, token_hash, expires_at),
    )
    db.commit()
    return raw_token


def verify_reset_token(db: sqlite3.Connection, raw_token: str) -> tuple[sqlite3.Row | None, int | None]:
    """Validate that a reset token exists, has not been used, and has not expired."""
    token = str(raw_token or "").strip()
    if len(token) < 20:
        return None, None

    row = db.execute(
        """
        SELECT t.id AS token_id, t.user_id, t.expires_at, t.used_at, u.email, u.full_name
        FROM password_reset_tokens t
        JOIN users u ON u.id = t.user_id
        WHERE t.token_hash = ?
        """,
        (hash_reset_token(token),),
    ).fetchone()
    if row is None or row["used_at"] is not None:
        return None, None

    expires_dt = _parse_iso_utc(row["expires_at"])
    if expires_dt is None or expires_dt <= _utcnow():
        return None, None

    return row, int(row["token_id"])


def consume_reset_token_and_update_password(
    db: sqlite3.Connection,
    raw_token: str,
    new_password: str,
) -> bool:
    """
    Atomically mark a valid one-time reset token as used and update the user's password.
    Returns True on success, False if the token is invalid, expired, or already used.
    """
    row, token_id = verify_reset_token(db, raw_token)
    if row is None or token_id is None:
        return False

    # Guard against concurrent double-consumption
    cursor = db.execute(
        """
        UPDATE password_reset_tokens
        SET used_at = datetime('now')
        WHERE id = ? AND used_at IS NULL
        """,
        (token_id,),
    )
    if cursor.rowcount == 0:
        return False

    db.execute(
        """
        UPDATE users
        SET password_hash = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (generate_password_hash(new_password), int(row["user_id"])),
    )
    # Invalidate any other remaining tokens for this user
    db.execute(
        """
        UPDATE password_reset_tokens
        SET used_at = datetime('now')
        WHERE user_id = ? AND used_at IS NULL
        """,
        (int(row["user_id"]),),
    )
    db.commit()
    return True


def send_password_reset_email(
    to_email: str,
    full_name: str,
    reset_url: str,
    expiry_minutes: int,
    config: dict,
) -> dict:
    """
    Send a password reset email via SMTP using environment configuration.
    Never logs SMTP passwords or raw reset links.
    """
    if not is_smtp_configured(config):
        return {
            "ok": False,
            "status": "not_connected",
            "error": "SMTP email delivery is not configured in .env.",
        }

    host = str(config["SMTP_HOST"]).strip()
    port = int(config.get("SMTP_PORT", 587))
    username = str(config.get("SMTP_USERNAME") or "").strip()
    password = str(config.get("SMTP_PASSWORD") or "")
    from_email = str(config["SMTP_FROM_EMAIL"]).strip()
    use_ssl = bool(config.get("SMTP_USE_SSL", False))
    use_tls = bool(config.get("SMTP_USE_TLS", True)) and not use_ssl
    timeout_s = max(3, min(int(config.get("SMTP_TIMEOUT_SECONDS", 10)), 30))

    msg = EmailMessage()
    msg["Subject"] = "Reset your SmartSpend password"
    msg["From"] = from_email
    msg["To"] = to_email

    plain_body = (
        f"Hi {full_name},\n\n"
        f"We received a request to reset your SmartSpend password.\n\n"
        f"Use the one-time link below (expires in {expiry_minutes} minutes):\n"
        f"{reset_url}\n\n"
        f"If you did not request this, you can safely ignore this email — your password will stay unchanged.\n\n"
        f"— SmartSpend"
    )
    msg.set_content(plain_body)

    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=timeout_s) as server:
                if username:
                    server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=timeout_s) as server:
                server.ehlo()
                if use_tls:
                    server.starttls()
                    server.ehlo()
                if username:
                    server.login(username, password)
                server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        logger.warning("SMTP password reset delivery failed (%s)", type(exc).__name__)
        return {
            "ok": False,
            "status": "failed",
            "error": f"Failed to send password reset email ({type(exc).__name__}).",
        }

    return {"ok": True, "status": "sent", "error": ""}
