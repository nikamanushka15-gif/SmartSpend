"""Meta WhatsApp Cloud API service: verification OTP, opt-in prefs, templates, and delivery log."""

from collections import deque
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import hmac
import logging
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import quote

import requests
from werkzeug.security import check_password_hash, generate_password_hash

from app.constants import CURRENCY_SYMBOLS, DEFAULT_CURRENCY

logger = logging.getLogger(__name__)


class _PhoneRateLimiter:
    """Thread-safe per-phone sliding-window rate limiter (avoids circular imports with assistant)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = {}

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._events.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(window_seconds - (now - dq[0])) + 1)
                return False, retry_after
            dq.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


whatsapp_chat_rate_limiter = _PhoneRateLimiter()

ALERT_TOGGLE_COLUMNS = {
    "daily_summary": "daily_summary",
    "budget_80": "budget_80",
    "budget_exceeded": "budget_exceeded",
    "recurring_reminder": "recurring_reminder",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _utcnow_iso() -> str:
    return _utcnow().isoformat()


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


def is_whatsapp_configured(config: dict) -> bool:
    """Return True only when both Meta WhatsApp Cloud API credentials are set."""
    token = (config.get("WHATSAPP_ACCESS_TOKEN") or "").strip()
    phone_id = (config.get("WHATSAPP_PHONE_NUMBER_ID") or "").strip()
    return bool(token and phone_id)


def normalize_phone_number(raw: str) -> tuple[str, str | None]:
    """
    Normalize a phone number to E.164 digits without '+' (as required by Meta Cloud API).
    Example: '+91 98765-43210' -> ('919876543210', None).
    """
    cleaned = re.sub(r"[\s\-\(\)\.]", "", str(raw or "").strip())
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]
    if not re.fullmatch(r"[1-9]\d{9,14}", cleaned):
        return "", "Enter a valid phone number with country code (10 to 15 digits, e.g. +919876543210)."
    return cleaned, None


def mask_phone(digits: str) -> str:
    """Mask phone number for logs and UI audit history (e.g. '******3210')."""
    if not digits:
        return "unknown"
    tail = digits[-4:] if len(digits) >= 4 else digits
    return ("*" * max(4, len(digits) - len(tail))) + tail


def get_whatsapp_preferences(db: sqlite3.Connection, user_id: int) -> dict:
    """Fetch WhatsApp linking and per-alert preferences for a single user."""
    row = db.execute(
        """
        SELECT user_id, phone_number, is_verified, verified_at, otp_hash, otp_expires_at,
               otp_attempts, opted_in, opted_in_at, daily_summary, budget_80,
               budget_exceeded, recurring_reminder, updated_at
        FROM whatsapp_preferences
        WHERE user_id = ?
        """,
        (user_id,),
    ).fetchone()
    if row is None:
        return {
            "user_id": user_id,
            "phone_number": "",
            "phone_masked": "",
            "is_verified": False,
            "verified_at": None,
            "has_pending_otp": False,
            "otp_expires_at": None,
            "opted_in": False,
            "opted_in_at": None,
            "daily_summary": False,
            "budget_80": False,
            "budget_exceeded": False,
            "recurring_reminder": False,
        }

    expires_dt = _parse_iso_utc(row["otp_expires_at"])
    has_pending = bool(row["otp_hash"] and expires_dt and expires_dt > _utcnow())
    phone = row["phone_number"] or ""
    return {
        "user_id": int(row["user_id"]),
        "phone_number": phone,
        "phone_masked": mask_phone(phone) if phone else "",
        "is_verified": bool(row["is_verified"]),
        "verified_at": row["verified_at"],
        "has_pending_otp": has_pending,
        "otp_expires_at": row["otp_expires_at"] if has_pending else None,
        "opted_in": bool(row["opted_in"]),
        "opted_in_at": row["opted_in_at"],
        "daily_summary": bool(row["daily_summary"]),
        "budget_80": bool(row["budget_80"]),
        "budget_exceeded": bool(row["budget_exceeded"]),
        "recurring_reminder": bool(row["recurring_reminder"]),
    }


def get_recent_deliveries(db: sqlite3.Connection, user_id: int, limit: int = 12) -> list[dict]:
    """Return recent WhatsApp delivery log entries belonging strictly to user_id."""
    rows = db.execute(
        """
        SELECT id, alert_type, template_name, recipient_masked, status,
               provider_message_id, http_status, error_message, created_at
        FROM whatsapp_delivery_log
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (user_id, int(limit)),
    ).fetchall()
    return [dict(r) for r in rows]


def send_template_message(
    phone_digits: str,
    template_name: str,
    body_params: list[str],
    config: dict,
    language_code: str | None = None,
    button_params: list[str] | None = None,
) -> dict:
    """
    Send a pre-approved template message via Meta WhatsApp Cloud API.
    Official endpoint: POST https://graph.facebook.com/{version}/{phone_number_id}/messages
    Supports optional button_params for authentication OTP templates (body + copy-code/URL button).
    Never logs access tokens or full phone numbers.
    """
    if not is_whatsapp_configured(config):
        return {
            "ok": False,
            "status": "not_connected",
            "message_id": None,
            "http_status": None,
            "error": "Not connected: WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID are not configured.",
        }

    token = str(config["WHATSAPP_ACCESS_TOKEN"]).strip()
    phone_id = str(config["WHATSAPP_PHONE_NUMBER_ID"]).strip()
    version = str(config.get("WHATSAPP_API_VERSION") or "v27.0").strip()
    lang_code = str(language_code or config.get("WHATSAPP_TEMPLATE_LANG") or "en_US").strip()
    timeout_s = max(3, min(int(config.get("WHATSAPP_TIMEOUT_SECONDS", 10)), 30))

    url = f"https://graph.facebook.com/{version}/{phone_id}/messages"
    components: list[dict] = []
    if body_params:
        components.append(
            {
                "type": "body",
                "parameters": [{"type": "text", "text": str(val)[:500]} for val in body_params],
            }
        )
    if button_params:
        components.append(
            {
                "type": "button",
                "sub_type": "url",
                "index": "0",
                "parameters": [{"type": "text", "text": str(val)[:500]} for val in button_params],
            }
        )

    template_obj: dict = {
        "name": template_name,
        "language": {"code": lang_code},
    }
    if components:
        template_obj["components"] = components

    payload = {
        "messaging_product": "whatsapp",
        "to": phone_digits,
        "type": "template",
        "template": template_obj,
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=timeout_s)
    except requests.RequestException as exc:
        logger.warning("WhatsApp Cloud API request failed (%s, template=%s)", type(exc).__name__, template_name)
        return {
            "ok": False,
            "status": "failed",
            "message_id": None,
            "http_status": None,
            "error": f"Could not reach Meta WhatsApp Cloud API ({type(exc).__name__}).",
        }

    http_status = int(resp.status_code)
    try:
        data = resp.json()
    except ValueError:
        data = {}

    if 200 <= http_status < 300:
        messages = data.get("messages") if isinstance(data, dict) else None
        msg_id = messages[0].get("id") if isinstance(messages, list) and messages and isinstance(messages[0], dict) else None
        return {
            "ok": True,
            "status": "sent",
            "message_id": msg_id,
            "http_status": http_status,
            "error": "",
        }

    # Extract concise Meta error message safely (never include auth token)
    meta_err = ""
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        meta_err = str(data["error"].get("message") or "").strip()[:240]
    if token and token in meta_err:
        meta_err = "[redacted]"
    logger.warning("WhatsApp Cloud API returned HTTP %s (template=%s)", http_status, template_name)
    return {
        "ok": False,
        "status": "failed",
        "message_id": None,
        "http_status": http_status,
        "error": meta_err or f"Meta WhatsApp Cloud API returned HTTP {http_status}.",
    }


def _record_delivery(
    db: sqlite3.Connection,
    user_id: int,
    alert_type: str,
    template_name: str,
    phone_digits: str,
    status: str,
    dedup_key: str | None = None,
    message_id: str | None = None,
    http_status: int | None = None,
    error_message: str = "",
) -> None:
    db.execute(
        """
        INSERT INTO whatsapp_delivery_log
            (user_id, alert_type, template_name, recipient_masked, dedup_key,
             status, provider_message_id, http_status, error_message)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            alert_type,
            template_name,
            mask_phone(phone_digits),
            dedup_key,
            status,
            message_id,
            http_status,
            error_message[:300],
        ),
    )


def start_phone_verification(db: sqlite3.Connection, user_id: int, raw_phone: str, config: dict) -> dict:
    """
    Validate phone number, send a real 6-digit OTP via Meta WhatsApp Cloud API
    using the configured authentication template, and store only the hashed OTP.
    Refuses honestly when credentials are missing — never fakes verification.
    """
    digits, err = normalize_phone_number(raw_phone)
    if err:
        return {"ok": False, "status": "invalid", "error": err}

    template_name = str(config.get("WHATSAPP_TEMPLATE_OTP") or "smartspend_verification_otp").strip()
    if not is_whatsapp_configured(config):
        return {
            "ok": False,
            "status": "not_connected",
            "error": "Not connected: Meta WhatsApp Cloud API credentials are missing in .env, so verification codes cannot be sent.",
        }

    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    expiry_min = max(3, min(int(config.get("WHATSAPP_OTP_EXPIRY_MINUTES", 10)), 30))
    expires_at = (_utcnow() + timedelta(minutes=expiry_min)).isoformat()

    otp_lang = (
        str(config.get("WHATSAPP_OTP_TEMPLATE_LANG") or "").strip()
        or str(config.get("WHATSAPP_TEMPLATE_LANG") or "").strip()
        or "en_US"
    )
    send_result = send_template_message(
        phone_digits=digits,
        template_name=template_name,
        body_params=[otp_code],
        button_params=[otp_code],
        language_code=otp_lang,
        config=config,
    )

    _record_delivery(
        db,
        user_id=user_id,
        alert_type="verification_otp",
        template_name=template_name,
        phone_digits=digits,
        status=send_result["status"],
        dedup_key=None,
        message_id=send_result["message_id"],
        http_status=send_result["http_status"],
        error_message=send_result["error"],
    )

    if not send_result["ok"]:
        db.commit()
        return {"ok": False, "status": send_result["status"], "error": send_result["error"]}

    # Reset verification & opt-in when linking/changing phone number until OTP is confirmed
    db.execute(
        """
        INSERT INTO whatsapp_preferences
            (user_id, phone_number, is_verified, verified_at, otp_hash, otp_expires_at,
             otp_attempts, opted_in, opted_in_at, updated_at)
        VALUES (?, ?, 0, NULL, ?, ?, 0, 0, NULL, datetime('now'))
        ON CONFLICT(user_id) DO UPDATE SET
            phone_number = excluded.phone_number,
            is_verified = 0,
            verified_at = NULL,
            otp_hash = excluded.otp_hash,
            otp_expires_at = excluded.otp_expires_at,
            otp_attempts = 0,
            opted_in = 0,
            opted_in_at = NULL,
            updated_at = datetime('now')
        """,
        (user_id, digits, generate_password_hash(otp_code), expires_at),
    )
    db.commit()
    return {
        "ok": True,
        "status": "sent",
        "phone_masked": mask_phone(digits),
        "expires_minutes": expiry_min,
        "message_id": send_result["message_id"],
    }


def confirm_phone_verification(db: sqlite3.Connection, user_id: int, raw_code: str, config: dict) -> dict:
    """Verify the submitted 6-digit OTP against the hashed code with expiry and attempt limits."""
    code = re.sub(r"\s+", "", str(raw_code or ""))
    if not re.fullmatch(r"\d{6}", code):
        return {"ok": False, "error": "Enter the 6-digit verification code sent to your WhatsApp."}

    row = db.execute(
        "SELECT otp_hash, otp_expires_at, otp_attempts FROM whatsapp_preferences WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if row is None or not row["otp_hash"]:
        return {"ok": False, "error": "No active verification code found. Request a new code first."}

    max_attempts = max(1, int(config.get("WHATSAPP_OTP_MAX_ATTEMPTS", 5)))
    attempts = int(row["otp_attempts"] or 0)
    if attempts >= max_attempts:
        db.execute(
            "UPDATE whatsapp_preferences SET otp_hash = NULL, otp_expires_at = NULL, updated_at = datetime('now') WHERE user_id = ?",
            (user_id,),
        )
        db.commit()
        return {"ok": False, "error": "Too many incorrect attempts. Please request a new verification code."}

    expires_dt = _parse_iso_utc(row["otp_expires_at"])
    if expires_dt is None or expires_dt <= _utcnow():
        db.execute(
            "UPDATE whatsapp_preferences SET otp_hash = NULL, otp_expires_at = NULL, updated_at = datetime('now') WHERE user_id = ?",
            (user_id,),
        )
        db.commit()
        return {"ok": False, "error": "Verification code has expired. Please request a new code."}

    if not check_password_hash(row["otp_hash"], code):
        new_attempts = attempts + 1
        db.execute(
            "UPDATE whatsapp_preferences SET otp_attempts = ?, updated_at = datetime('now') WHERE user_id = ?",
            (new_attempts, user_id),
        )
        db.commit()
        remaining = max(0, max_attempts - new_attempts)
        return {"ok": False, "error": f"Incorrect verification code. {remaining} attempt(s) remaining."}

    db.execute(
        """
        UPDATE whatsapp_preferences
        SET is_verified = 1,
            verified_at = datetime('now'),
            otp_hash = NULL,
            otp_expires_at = NULL,
            otp_attempts = 0,
            updated_at = datetime('now')
        WHERE user_id = ?
        """,
        (user_id,),
    )
    db.commit()
    return {"ok": True}


def update_whatsapp_preferences(
    db: sqlite3.Connection,
    user_id: int,
    opted_in: bool,
    daily_summary: bool,
    budget_80: bool,
    budget_exceeded: bool,
    recurring_reminder: bool,
) -> dict:
    """Save explicit opt-in and per-notification toggles. Refuses opt-in unless verified."""
    row = db.execute(
        "SELECT is_verified, opted_in_at FROM whatsapp_preferences WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if row is None or not row["is_verified"]:
        if opted_in:
            return {"ok": False, "error": "Verify your WhatsApp number before opting in to notifications."}
        return {"ok": False, "error": "Link and verify a WhatsApp number first."}

    opted_in_int = 1 if opted_in else 0
    opted_in_at = row["opted_in_at"] or _utcnow_iso() if opted_in else None

    db.execute(
        """
        UPDATE whatsapp_preferences
        SET opted_in = ?,
            opted_in_at = ?,
            daily_summary = ?,
            budget_80 = ?,
            budget_exceeded = ?,
            recurring_reminder = ?,
            updated_at = datetime('now')
        WHERE user_id = ?
        """,
        (
            opted_in_int,
            opted_in_at,
            1 if daily_summary else 0,
            1 if budget_80 else 0,
            1 if budget_exceeded else 0,
            1 if recurring_reminder else 0,
            user_id,
        ),
    )
    db.commit()
    return {"ok": True}


def disconnect_whatsapp(db: sqlite3.Connection, user_id: int) -> None:
    """Unlink phone number, revoke opt-in, clear OTP and disable all alerts."""
    db.execute(
        """
        UPDATE whatsapp_preferences
        SET phone_number = '',
            is_verified = 0,
            verified_at = NULL,
            otp_hash = NULL,
            otp_expires_at = NULL,
            otp_attempts = 0,
            opted_in = 0,
            opted_in_at = NULL,
            daily_summary = 0,
            budget_80 = 0,
            budget_exceeded = 0,
            recurring_reminder = 0,
            updated_at = datetime('now')
        WHERE user_id = ?
        """,
        (user_id,),
    )
    db.execute(
        """
        UPDATE whatsapp_link_codes
        SET used_at = datetime('now')
        WHERE user_id = ? AND used_at IS NULL
        """,
        (user_id,),
    )
    db.commit()


LINK_CODE_PATTERN = re.compile(r"^LINK\s+(SS-[0-9A-F]{12})$", re.IGNORECASE)


def _hash_link_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


def is_connect_link_configured(config: dict) -> bool:
    """Return True when a valid WHATSAPP_BUSINESS_NUMBER is configured for wa.me links."""
    digits, err = normalize_phone_number(str(config.get("WHATSAPP_BUSINESS_NUMBER") or ""))
    return bool(digits and not err)


def create_whatsapp_link_code(db: sqlite3.Connection, user_id: int, config: dict) -> dict:
    """
    Generate a cryptographically random, one-time, expiring link code and wa.me URL
    for user-initiated WhatsApp linking. Stores only the SHA-256 hash in the database.
    Never links the account until the webhook receives this code from the user's WhatsApp.
    """
    biz_digits, err = normalize_phone_number(str(config.get("WHATSAPP_BUSINESS_NUMBER") or ""))
    if err:
        return {
            "ok": False,
            "status": "not_connected",
            "error": "Not connected: set WHATSAPP_BUSINESS_NUMBER (with country code) in .env to enable Connect WhatsApp.",
        }

    expiry_min = max(1, min(int(config.get("WHATSAPP_LINK_CODE_EXPIRY_MINUTES", 10)), 30))
    code = f"SS-{secrets.token_hex(6).upper()}"
    code_hash = _hash_link_code(code)
    expires_at = (_utcnow() + timedelta(minutes=expiry_min)).isoformat()

    # Invalidate older unused link codes for this user
    db.execute(
        "UPDATE whatsapp_link_codes SET used_at = datetime('now') WHERE user_id = ? AND used_at IS NULL",
        (user_id,),
    )
    db.execute(
        """
        INSERT INTO whatsapp_link_codes (user_id, code_hash, expires_at)
        VALUES (?, ?, ?)
        """,
        (user_id, code_hash, expires_at),
    )
    db.commit()

    prefill = f"LINK {code}"
    wa_me_url = f"https://wa.me/{biz_digits}?text={quote(prefill, safe='')}"
    return {
        "ok": True,
        "code": code,
        "prefill_text": prefill,
        "wa_me_url": wa_me_url,
        "expires_minutes": expiry_min,
        "expires_at": expires_at,
    }


def consume_whatsapp_link_code(db: sqlite3.Connection, raw_code: str, sender_digits: str) -> int | None:
    """
    Atomically consume a valid, unused, unexpired link code received via the signed webhook.
    Links sender_digits to that account (is_verified=1, opted_in=1) and returns user_id,
    or returns None if invalid, expired, or already used.
    """
    code = str(raw_code or "").strip().upper()
    if not re.fullmatch(r"SS-[0-9A-F]{12}", code):
        return None

    row = db.execute(
        "SELECT id, user_id, expires_at, used_at FROM whatsapp_link_codes WHERE code_hash = ?",
        (_hash_link_code(code),),
    ).fetchone()
    if row is None or row["used_at"] is not None:
        return None

    expires_dt = _parse_iso_utc(row["expires_at"])
    if expires_dt is None or expires_dt <= _utcnow():
        return None

    token_id = int(row["id"])
    user_id = int(row["user_id"])

    # Guard against concurrent or repeated use of the same code
    cursor = db.execute(
        "UPDATE whatsapp_link_codes SET used_at = datetime('now') WHERE id = ? AND used_at IS NULL",
        (token_id,),
    )
    if cursor.rowcount == 0:
        return None

    # Invalidate any other remaining unused link codes for this user
    db.execute(
        "UPDATE whatsapp_link_codes SET used_at = datetime('now') WHERE user_id = ? AND used_at IS NULL",
        (user_id,),
    )

    # Ensure this sender's phone number is never left linked to an older/stale account
    db.execute(
        """
        UPDATE whatsapp_preferences
        SET phone_number = '',
            is_verified = 0,
            verified_at = NULL,
            opted_in = 0,
            opted_in_at = NULL,
            daily_summary = 0,
            budget_80 = 0,
            budget_exceeded = 0,
            recurring_reminder = 0,
            updated_at = datetime('now')
        WHERE phone_number = ? AND user_id != ?
        """,
        (sender_digits, user_id),
    )

    # Link verified sender number and record explicit opt-in from the user-initiated message
    db.execute(
        """
        INSERT INTO whatsapp_preferences
            (user_id, phone_number, is_verified, verified_at, otp_hash, otp_expires_at,
             otp_attempts, opted_in, opted_in_at, updated_at)
        VALUES (?, ?, 1, datetime('now'), NULL, NULL, 0, 1, datetime('now'), datetime('now'))
        ON CONFLICT(user_id) DO UPDATE SET
            phone_number = excluded.phone_number,
            is_verified = 1,
            verified_at = datetime('now'),
            otp_hash = NULL,
            otp_expires_at = NULL,
            otp_attempts = 0,
            opted_in = 1,
            opted_in_at = datetime('now'),
            updated_at = datetime('now')
        """,
        (user_id, sender_digits),
    )
    db.commit()
    return user_id


def send_user_whatsapp_alert(
    db: sqlite3.Connection,
    user_id: int,
    alert_type: str,
    template_name: str,
    body_params: list[str],
    dedup_key: str,
    config: dict,
) -> dict:
    """
    Send a deduplicated WhatsApp template alert if and only if:
    1. Meta Cloud API credentials are configured.
    2. User has a verified phone number AND explicit opt-in enabled.
    3. User enabled the specific alert toggle.
    4. dedup_key has not already been reserved/sent for this user.
    """
    toggle_col = ALERT_TOGGLE_COLUMNS.get(alert_type)
    if not toggle_col:
        return {"ok": False, "status": "skipped", "error": "Unknown alert type."}

    if not is_whatsapp_configured(config):
        return {"ok": False, "status": "not_connected", "error": "Not connected."}

    # Defense in depth: never send WhatsApp alerts to isolated demo accounts
    demo_row = db.execute("SELECT COALESCE(is_demo, 0) AS is_demo FROM users WHERE id = ?", (user_id,)).fetchone()
    if demo_row is not None and bool(demo_row["is_demo"]):
        return {"ok": False, "status": "skipped", "error": "WhatsApp is disabled for demo accounts."}

    prefs = get_whatsapp_preferences(db, user_id)
    if not prefs["phone_number"] or not prefs["is_verified"]:
        return {"ok": False, "status": "skipped", "error": "Phone number not verified."}
    if not prefs["opted_in"]:
        return {"ok": False, "status": "skipped", "error": "User has not opted in to WhatsApp notifications."}
    if not prefs.get(toggle_col):
        return {"ok": False, "status": "skipped", "error": f"Alert type '{alert_type}' is disabled."}

    # Reserve dedup slot atomically BEFORE calling the external API to prevent duplicate sends
    cursor = db.execute(
        """
        INSERT OR IGNORE INTO whatsapp_delivery_log
            (user_id, alert_type, template_name, recipient_masked, dedup_key, status)
        VALUES (?, ?, ?, ?, ?, 'pending')
        """,
        (user_id, alert_type, template_name, mask_phone(prefs["phone_number"]), dedup_key),
    )
    if cursor.rowcount == 0:
        return {"ok": False, "status": "duplicate", "error": "Duplicate alert suppressed."}
    log_id = cursor.lastrowid
    db.commit()

    result = send_template_message(
        phone_digits=prefs["phone_number"],
        template_name=template_name,
        body_params=body_params,
        config=config,
    )

    # Clear dedup_key on hard failure only? Keep status recorded for audit; clear dedup_key so retry is possible
    if result["ok"]:
        db.execute(
            """
            UPDATE whatsapp_delivery_log
            SET status = 'sent',
                provider_message_id = ?,
                http_status = ?,
                error_message = ''
            WHERE id = ?
            """,
            (result["message_id"], result["http_status"], log_id),
        )
    else:
        db.execute(
            """
            UPDATE whatsapp_delivery_log
            SET status = ?,
                dedup_key = NULL,
                http_status = ?,
                error_message = ?
            WHERE id = ?
            """,
            (result["status"], result["http_status"], result["error"][:300], log_id),
        )
    db.commit()
    return result


def send_daily_summary_for_user(
    db: sqlite3.Connection,
    user_id: int,
    config: dict,
    target_date: str | None = None,
) -> dict:
    """Compute real daily income/expense totals and send the approved daily summary template."""
    day_str = target_date or date.today().isoformat()
    totals = db.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0) AS inc,
            COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS exp
        FROM transactions
        WHERE user_id = ? AND tx_date = ?
        """,
        (user_id, day_str),
    ).fetchone()

    inc = Decimal(str(totals["inc"] if totals else 0))
    exp = Decimal(str(totals["exp"] if totals else 0))
    net = inc - exp

    settings_row = db.execute("SELECT currency FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
    code = settings_row["currency"] if settings_row else DEFAULT_CURRENCY
    symbol = CURRENCY_SYMBOLS.get(code, "₹")

    template_name = str(config.get("WHATSAPP_TEMPLATE_DAILY_SUMMARY") or "smartspend_daily_summary").strip()
    params = [
        day_str,
        f"{symbol}{inc:,.2f}",
        f"{symbol}{exp:,.2f}",
        f"{symbol}{net:,.2f}",
    ]
    return send_user_whatsapp_alert(
        db,
        user_id=user_id,
        alert_type="daily_summary",
        template_name=template_name,
        body_params=params,
        dedup_key=f"wa:daily_summary:{day_str}",
        config=config,
    )


def send_daily_summaries_for_all_opted_in(db: sqlite3.Connection, config: dict, target_date: str | None = None) -> dict:
    """Dispatch daily summaries to every verified, opted-in user who enabled daily_summary."""
    if not is_whatsapp_configured(config):
        return {"ok": False, "status": "not_connected", "sent": 0, "failed": 0, "skipped": 0}

    rows = db.execute(
        """
        SELECT user_id
        FROM whatsapp_preferences
        WHERE is_verified = 1 AND opted_in = 1 AND daily_summary = 1 AND phone_number != ''
        """
    ).fetchall()

    counts = {"ok": True, "status": "completed", "sent": 0, "failed": 0, "skipped": 0}
    for row in rows:
        res = send_daily_summary_for_user(db, int(row["user_id"]), config=config, target_date=target_date)
        if res.get("ok"):
            counts["sent"] += 1
        elif res.get("status") in ("duplicate", "skipped"):
            counts["skipped"] += 1
        else:
            counts["failed"] += 1
    return counts


# --- Phase 4D: WhatsApp Cloud API Webhook & Chat Assistant ---


def is_webhook_configured(config: dict) -> bool:
    """Return True only when both Meta webhook verification token and app secret are configured."""
    verify_token = (config.get("WHATSAPP_VERIFY_TOKEN") or "").strip()
    app_secret = (config.get("WHATSAPP_APP_SECRET") or "").strip()
    return bool(verify_token and app_secret)


def verify_webhook_signature(raw_body: bytes, signature_header: str | None, app_secret: str) -> bool:
    """
    Verify Meta's X-Hub-Signature-256 HMAC-SHA256 header against the raw request body.
    Rejects missing secrets, missing/malformed headers, and mismatched digests.
    """
    secret = (app_secret or "").strip()
    header = (signature_header or "").strip()
    if not secret or not header.startswith("sha256="):
        return False

    provided_hex = header[len("sha256="):].strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", provided_hex):
        return False

    expected_hex = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_hex, provided_hex)


def to_plain_short_text(raw_text: str, max_len: int = 1000) -> str:
    """Convert assistant output into short, clean plain text suitable for WhatsApp chat."""
    text = str(raw_text or "")
    # Remove common markdown formatting safely
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    limit = max(100, int(max_len))
    if len(text) <= limit:
        return text

    clipped = text[: limit - 3]
    cut = max(clipped.rfind("\n"), clipped.rfind(" "))
    if cut > limit // 2:
        clipped = clipped[:cut]
    return clipped.rstrip() + "..."


def send_text_message(phone_digits: str, text_body: str, config: dict) -> dict:
    """
    Send a plain-text reply via Meta WhatsApp Cloud API (valid inside the 24h customer-service window).
    Never simulates delivery when credentials are missing and never logs tokens or full phone numbers.
    """
    if not is_whatsapp_configured(config):
        return {
            "ok": False,
            "status": "not_connected",
            "message_id": None,
            "http_status": None,
            "error": "Not connected: WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID are not configured.",
        }

    token = str(config["WHATSAPP_ACCESS_TOKEN"]).strip()
    phone_id = str(config["WHATSAPP_PHONE_NUMBER_ID"]).strip()
    version = str(config.get("WHATSAPP_API_VERSION") or "v27.0").strip()
    timeout_s = max(3, min(int(config.get("WHATSAPP_TIMEOUT_SECONDS", 10)), 30))
    max_reply_len = max(100, min(int(config.get("WHATSAPP_CHAT_MAX_REPLY_LEN", 1000)), 4096))

    url = f"https://graph.facebook.com/{version}/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": phone_digits,
        "type": "text",
        "text": {
            "preview_url": False,
            "body": to_plain_short_text(text_body, max_len=max_reply_len),
        },
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=timeout_s)
    except requests.RequestException as exc:
        logger.warning("WhatsApp chat reply request failed (%s)", type(exc).__name__)
        return {
            "ok": False,
            "status": "failed",
            "message_id": None,
            "http_status": None,
            "error": f"Could not reach Meta WhatsApp Cloud API ({type(exc).__name__}).",
        }

    http_status = int(resp.status_code)
    try:
        data = resp.json()
    except ValueError:
        data = {}

    if 200 <= http_status < 300:
        messages = data.get("messages") if isinstance(data, dict) else None
        msg_id = messages[0].get("id") if isinstance(messages, list) and messages and isinstance(messages[0], dict) else None
        return {
            "ok": True,
            "status": "sent",
            "message_id": msg_id,
            "http_status": http_status,
            "error": "",
        }

    meta_err = ""
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        meta_err = str(data["error"].get("message") or "").strip()[:240]
    if token and token in meta_err:
        meta_err = "[redacted]"
    logger.warning("WhatsApp chat reply returned HTTP %s", http_status)
    return {
        "ok": False,
        "status": "failed",
        "message_id": None,
        "http_status": http_status,
        "error": meta_err or f"Meta WhatsApp Cloud API returned HTTP {http_status}.",
    }


def find_opted_in_user_by_phone(db: sqlite3.Connection, phone_digits: str) -> sqlite3.Row | None:
    """
    Match a normalized sender phone number ONLY to a user who is linked,
    verified, AND explicitly opted in to WhatsApp.
    """
    return db.execute(
        """
        SELECT u.id, COALESCE(s.currency, ?) AS currency
        FROM whatsapp_preferences wp
        JOIN users u ON u.id = wp.user_id
        LEFT JOIN user_settings s ON s.user_id = u.id
        WHERE wp.phone_number = ? AND wp.is_verified = 1 AND wp.opted_in = 1
        LIMIT 1
        """,
        (DEFAULT_CURRENCY, phone_digits),
    ).fetchone()


def opt_out_whatsapp_user(db: sqlite3.Connection, user_id: int) -> None:
    """Turn off WhatsApp opt-in and all alert toggles immediately (used by STOP command)."""
    db.execute(
        """
        UPDATE whatsapp_preferences
        SET opted_in = 0,
            opted_in_at = NULL,
            daily_summary = 0,
            budget_80 = 0,
            budget_exceeded = 0,
            recurring_reminder = 0,
            updated_at = datetime('now')
        WHERE user_id = ?
        """,
        (user_id,),
    )
    db.commit()


def try_claim_incoming_message(
    db: sqlite3.Connection,
    message_id: str,
    sender_digits: str,
    user_id: int | None = None,
) -> bool:
    """
    Atomically claim a Meta WhatsApp message ID so webhook retries never produce duplicate replies.
    Returns True if this is the first time seeing message_id, False if duplicate.
    """
    cursor = db.execute(
        """
        INSERT OR IGNORE INTO whatsapp_processed_messages (message_id, sender_masked, user_id)
        VALUES (?, ?, ?)
        """,
        (message_id, mask_phone(sender_digits), user_id),
    )
    db.commit()
    return cursor.rowcount > 0


def _record_chat_delivery(
    db: sqlite3.Connection,
    user_id: int | None,
    phone_digits: str,
    message_id: str,
    send_result: dict,
) -> None:
    db.execute(
        """
        INSERT OR IGNORE INTO whatsapp_delivery_log
            (user_id, alert_type, template_name, recipient_masked, dedup_key,
             status, provider_message_id, http_status, error_message)
        VALUES (?, 'chat_reply', 'session_text_reply', ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            mask_phone(phone_digits),
            f"wa_reply:{message_id}",
            send_result["status"],
            send_result["message_id"],
            send_result["http_status"],
            send_result["error"][:300],
        ),
    )
    db.commit()


def handle_incoming_whatsapp_message(
    db: sqlite3.Connection,
    sender_phone: str,
    message_id: str,
    text_body: str,
    config: dict,
) -> dict:
    """
    Process a single verified incoming WhatsApp text message securely:
    1. Deduplicate by Meta message_id.
    2. Validate sender number and enforce per-number rate limit.
    3. Enforce max incoming message length.
    4. Match sender ONLY to verified + opted-in user; never leak financial data otherwise.
    5. Support 'stop' opt-out command and reuse ask_assistant for financial questions.
    6. Reply with short plain text via Cloud API and log delivery status.
    """
    msg_id = str(message_id or "").strip()
    sender_digits, err = normalize_phone_number(sender_phone)
    if not msg_id or err:
        return {"status": "ignored", "replied": False}

    # Claim message ID first so duplicate webhook retries never hit rate limit or resend
    if not try_claim_incoming_message(db, msg_id, sender_digits):
        return {"status": "duplicate", "replied": False}

    # Rate limit per sender phone number
    rate_limit = max(1, int(config.get("WHATSAPP_CHAT_RATE_LIMIT_PER_MIN", 10)))
    allowed, retry_after = whatsapp_chat_rate_limiter.check(sender_digits, limit=rate_limit, window_seconds=60)
    if not allowed:
        return {"status": "rate_limited", "replied": False, "retry_after": retry_after}

    user_row = find_opted_in_user_by_phone(db, sender_digits)
    user_id = int(user_row["id"]) if user_row is not None else None
    if user_id is not None:
        db.execute(
            "UPDATE whatsapp_processed_messages SET user_id = ? WHERE message_id = ?",
            (user_id, msg_id),
        )
        db.commit()

    clean_text = str(text_body or "").strip()
    max_msg_len = max(20, int(config.get("WHATSAPP_CHAT_MAX_MESSAGE_LEN", 500)))
    max_reply_len = max(100, int(config.get("WHATSAPP_CHAT_MAX_REPLY_LEN", 1000)))

    # Handle user-initiated wa.me one-time link code BEFORE normal linked-user lookup
    link_match = LINK_CODE_PATTERN.match(clean_text)
    if link_match:
        linked_uid = consume_whatsapp_link_code(db, link_match.group(1), sender_digits)
        if linked_uid is not None:
            user_id = linked_uid
            db.execute(
                "UPDATE whatsapp_processed_messages SET user_id = ? WHERE message_id = ?",
                (linked_uid, msg_id),
            )
            db.commit()
            reply_text = (
                "Your WhatsApp number is now linked and opted in to SmartSpend. "
                "You can ask questions like 'How much did I spend this month?' or manage alerts in Settings. "
                "Send STOP anytime to turn it off."
            )
            outcome = "linked"
        else:
            reply_text = (
                "That SmartSpend link code is invalid, expired, or already used. "
                "Please click Connect WhatsApp in SmartSpend Settings to generate a new code."
            )
            outcome = "invalid_link_code"
    # Never reveal any financial data to unlinked, unverified, or opted-out numbers
    elif user_row is None:
        reply_text = (
            "Your WhatsApp number is not linked, verified, and opted in to SmartSpend. "
            "Please link and verify it in SmartSpend Settings to use the chat assistant."
        )
        outcome = "unlinked"
    elif clean_text.lower() == "stop":
        opt_out_whatsapp_user(db, user_id)
        reply_text = (
            "SmartSpend WhatsApp alerts and chat assistant are now turned off for your account. "
            "You can re-enable them anytime in SmartSpend Settings."
        )
        outcome = "opted_out"
    elif not clean_text:
        reply_text = (
            "Send a short finance question like 'How much did I spend this month?' "
            "or 'What is my budget status?'. Send STOP to turn off WhatsApp."
        )
        outcome = "empty"
    elif len(clean_text) > max_msg_len:
        reply_text = (
            f"Please keep your message under {max_msg_len} characters. "
            "Try asking about this month's spending, highest category, or budget status."
        )
        outcome = "too_long"
    else:
        # Lazy import breaks circular dependency: budgets -> whatsapp -> assistant -> budgets
        from app.services.assistant import ask_assistant

        assistant_result = ask_assistant(
            db,
            user_id=user_id,
            currency=user_row["currency"],
            question=clean_text,
            api_key=str(config.get("GEMINI_API_KEY") or ""),
            model=str(config.get("GEMINI_MODEL") or "gemini-3.5-flash-lite"),
            timeout_ms=int(config.get("GEMINI_TIMEOUT_MS", 15000)),
        )
        reply_text = to_plain_short_text(assistant_result["answer"], max_len=max_reply_len)
        outcome = "answered"

    send_result = send_text_message(sender_digits, reply_text, config=config)
    _record_chat_delivery(db, user_id, sender_digits, msg_id, send_result)

    return {
        "status": send_result["status"] if not send_result["ok"] else outcome,
        "delivery_status": send_result["status"],
        "replied": bool(send_result["ok"]),
    }
