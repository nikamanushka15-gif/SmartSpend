"""Authentication routes: register, login, logout, and SMTP password reset."""

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app.constants import DEFAULT_CURRENCY
from app.db import get_db
from app.security import is_safe_redirect_url, validate_email, validate_password
from app.services.demo import create_isolated_demo_account, demo_rate_limiter
from app.services.email_service import (
    consume_reset_token_and_update_password,
    create_password_reset_token,
    is_email_configured,
    send_password_reset_email,
    verify_reset_token,
)

bp = Blueprint("auth", __name__)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("dashboard.index"))

    form_data = {"full_name": "", "email": ""}

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        form_data = {"full_name": full_name, "email": email}
        errors = []

        if len(full_name) < 2 or len(full_name) > 80:
            errors.append("Full name must be between 2 and 80 characters.")
        if not validate_email(email):
            errors.append("Please enter a valid email address.")
        pw_error = validate_password(password)
        if pw_error:
            errors.append(pw_error)
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            db = get_db()
            existing = db.execute("SELECT id FROM users WHERE lower(email) = ?", (email,)).fetchone()
            if existing is not None:
                errors.append("An account with this email already exists.")
            else:
                password_hash = generate_password_hash(password)
                cursor = db.execute(
                    "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?)",
                    (full_name, email, password_hash),
                )
                user_id = cursor.lastrowid
                db.execute(
                    "INSERT INTO user_settings (user_id, currency, date_format, theme) VALUES (?, ?, 'YYYY-MM-DD', 'dark')",
                    (user_id, DEFAULT_CURRENCY),
                )
                db.commit()

                # Rotate session safely after registration
                session.clear()
                session["user_id"] = user_id
                session.permanent = True
                flash(f"Welcome to SmartSpend, {full_name}! Your account is ready.", "success")
                return redirect(url_for("dashboard.index"))

        for err in errors:
            flash(err, "error")

    return render_template("auth/register.html", form_data=form_data)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("dashboard.index"))

    email_value = ""
    next_url = request.args.get("next", "")

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        remember = request.form.get("remember") == "on"
        next_url = request.form.get("next", "")
        email_value = email

        if not email or not password:
            flash("Please enter both your email and password.", "error")
        else:
            db = get_db()
            user = db.execute(
                "SELECT id, full_name, email, password_hash FROM users WHERE lower(email) = ?",
                (email,),
            ).fetchone()

            # Use generic message to avoid revealing whether an email is registered
            if user is None or not check_password_hash(user["password_hash"], password):
                flash("Invalid email or password.", "error")
            else:
                session.clear()
                session["user_id"] = user["id"]
                session.permanent = remember
                flash(f"Welcome back, {user['full_name']}!", "success")
                if is_safe_redirect_url(next_url):
                    return redirect(next_url)
                return redirect(url_for("dashboard.index"))

    return render_template("auth/login.html", email_value=email_value, next_url=next_url)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out securely.", "info")
    return redirect(url_for("auth.login"))


@bp.route("/demo", methods=["POST"])
def start_demo():
    """Create an isolated per-visitor demo account with sample data (email/WhatsApp/paid APIs disabled)."""
    ip_key = (request.remote_addr or "unknown")[:64]
    allowed, _retry = demo_rate_limiter.check(ip_key, limit=10, window_seconds=60)
    if not allowed:
        flash("Too many demo sessions started recently. Please wait a minute and try again.", "warning")
        return redirect(url_for("auth.login"))

    db = get_db()
    demo_user = create_isolated_demo_account(db)

    session.clear()
    session["user_id"] = demo_user["id"]
    session.permanent = False
    flash(
        "Welcome to your isolated Demo Account! Sample data is private to you. "
        "Email, WhatsApp, and paid API calls are disabled.",
        "info",
    )
    return redirect(url_for("dashboard.index"))


@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Send a one-time expiring password reset link via Brevo HTTPS API or SMTP."""
    email_connected = is_email_configured(current_app.config)
    submitted = False

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not validate_email(email):
            flash("Please enter a valid email address.", "error")
        elif not email_connected:
            flash(
                "Password reset email delivery is not connected yet (set BREVO_API_KEY + BREVO_SENDER_EMAIL "
                "or SMTP settings in environment variables). No reset email was sent.",
                "warning",
            )
        else:
            submitted = True
            db = get_db()
            user = db.execute(
                "SELECT id, full_name, email, COALESCE(is_demo, 0) AS is_demo FROM users WHERE lower(email) = ?",
                (email,),
            ).fetchone()
            if user is not None and not bool(user["is_demo"]):
                expiry_min = int(current_app.config.get("PASSWORD_RESET_TOKEN_EXPIRY_MINUTES", 30))
                raw_token = create_password_reset_token(db, int(user["id"]), expiry_minutes=expiry_min)
                base_url = (current_app.config.get("APP_BASE_URL") or "").strip().rstrip("/")
                if base_url:
                    reset_url = f"{base_url}{url_for('auth.reset_password', token=raw_token)}"
                else:
                    reset_url = url_for("auth.reset_password", token=raw_token, _external=True)
                send_password_reset_email(
                    to_email=user["email"],
                    full_name=user["full_name"],
                    reset_url=reset_url,
                    expiry_minutes=expiry_min,
                    config=current_app.config,
                )
            # Always show the same generic message to prevent email enumeration
            flash(
                "If an account with that email exists, a one-time password reset link has been sent.",
                "info",
            )

    return render_template("auth/forgot_password.html", submitted=submitted, smtp_connected=email_connected)


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    """Consume a one-time expiring password reset token and set a new password."""
    db = get_db()
    token_row, _ = verify_reset_token(db, token)
    if token_row is None:
        return render_template("auth/reset_password.html", valid=False, token=token), 400

    if request.method == "POST":
        new_password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        pw_err = validate_password(new_password)
        if pw_err:
            errors.append(pw_err)
        if new_password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            updated = consume_reset_token_and_update_password(db, token, new_password)
            if not updated:
                flash("This reset link has expired or has already been used.", "error")
                return render_template("auth/reset_password.html", valid=False, token=token), 400
            session.clear()
            flash("Your password has been reset successfully. Please log in.", "success")
            return redirect(url_for("auth.login"))

        for err in errors:
            flash(err, "error")

    return render_template("auth/reset_password.html", valid=True, token=token)
