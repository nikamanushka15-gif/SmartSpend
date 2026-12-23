"""Authentication, CSRF protection, and backend validation helpers."""

import hmac
import re
import secrets
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import wraps
from urllib.parse import urlparse

from flask import (
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    request,
    session,
    url_for,
)

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
HEX_COLOR_REGEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def generate_csrf_token() -> str:
    """Return the session's CSRF token, creating one if absent."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def verify_csrf_token() -> None:
    """Validate CSRF token on state-changing requests."""
    if not current_app.config.get("CSRF_ENABLED", True):
        return

    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return

    # External Meta webhook verifies X-Hub-Signature-256 HMAC instead of session CSRF
    if request.path in ("/webhooks/whatsapp", "/api/cron/price-watches"):
        return

    expected = session.get("csrf_token", "")
    submitted = (
        request.headers.get("X-CSRF-Token")
        or request.form.get("csrf_token")
        or ""
    )

    if not expected or not submitted or not hmac.compare_digest(expected, submitted):
        if request.path.startswith("/api/"):
            abort(403, description="Invalid or missing CSRF token.")
        flash("Your session form token expired. Please try again.", "error")
        abort(403, description="Invalid or missing CSRF token.")


def login_required(view):
    """Protect routes so only authenticated users can access them."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required."}), 401
            flash("Please log in to access SmartSpend.", "warning")
            return redirect(url_for("auth.login", next=request.full_path if request.query_string else request.path))
        return view(*args, **kwargs)

    return wrapped_view


def is_safe_redirect_url(target: str) -> bool:
    """Ensure redirect targets stay within this application (prevents open redirects)."""
    if not target:
        return False
    parsed = urlparse(target)
    return parsed.scheme == "" and parsed.netloc == "" and target.startswith("/") and not target.startswith("//")


def validate_email(email: str) -> bool:
    """Return True if email looks syntactically valid."""
    return bool(email and len(email) <= 254 and EMAIL_REGEX.match(email))


def validate_password(password: str) -> str | None:
    """Return an error message if password is too weak, or None if valid."""
    if not password or len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must include at least one letter and one number."
    return None


def parse_positive_amount(raw_value: str) -> float | None:
    """Safely parse a positive monetary amount rounded to 2 decimal places."""
    if raw_value is None:
        return None
    cleaned = str(raw_value).strip().replace(",", "")
    if not cleaned:
        return None
    try:
        dec = Decimal(cleaned)
    except InvalidOperation:
        return None

    if dec.is_nan() or dec.is_infinite() or dec <= 0 or dec > Decimal("999999999.99"):
        return None

    return float(round(dec, 2))


def parse_iso_date(raw_date: str) -> str | None:
    """Validate and return a YYYY-MM-DD date string, or None if invalid."""
    if not raw_date:
        return None
    value = str(raw_date).strip()
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None
    return parsed.strftime("%Y-%m-%d")


def validate_hex_color(raw_color: str, fallback: str = "#38bdf8") -> str:
    """Return a validated #RRGGBB color string."""
    value = (raw_color or "").strip()
    if HEX_COLOR_REGEX.match(value):
        return value.lower()
    return fallback
