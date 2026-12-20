"""Authentication routes: register, login, logout, and forgot-password status."""

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app.constants import DEFAULT_CURRENCY
from app.db import get_db
from app.security import is_safe_redirect_url, validate_email, validate_password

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


@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Honest forgot-password workflow until SMTP email delivery is configured."""
    submitted = False
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not validate_email(email):
            flash("Please enter a valid email address.", "error")
        else:
            submitted = True
            flash(
                "Password reset email delivery is not configured yet in this local setup. "
                "SMTP integration will be enabled in a future phase.",
                "info",
            )
    return render_template("auth/forgot_password.html", submitted=submitted)
