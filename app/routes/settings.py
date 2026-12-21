"""Settings routes: profile, password change, currency, date format, and theme."""

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app.constants import ALLOWED_THEMES, CURRENCY_SYMBOLS, DATE_FORMATS, DATE_FORMAT_STRFTIME, THEMES
from app.db import get_db
from app.security import login_required, validate_email, validate_password

bp = Blueprint("settings", __name__)


@bp.route("/settings")
@login_required
def index():
    return render_template(
        "settings/index.html",
        active_nav="settings",
        page_title="Settings",
        page_subtitle="Manage your profile, security, currency, date format, and appearance",
        currencies=CURRENCY_SYMBOLS,
        date_formats=DATE_FORMATS,
        themes=THEMES,
        user_settings=g.user_settings,
    )


@bp.route("/settings/profile", methods=["POST"])
@login_required
def update_profile():
    db = get_db()
    user_id = g.user["id"]

    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    errors = []

    if len(full_name) < 2 or len(full_name) > 80:
        errors.append("Full name must be between 2 and 80 characters.")
    if not validate_email(email):
        errors.append("Please enter a valid email address.")
    else:
        dup = db.execute(
            "SELECT id FROM users WHERE lower(email) = ? AND id != ?",
            (email, user_id),
        ).fetchone()
        if dup is not None:
            errors.append("Another account is already registered with that email address.")

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("settings.index"))

    db.execute(
        """
        UPDATE users
        SET full_name = ?, email = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (full_name, email, user_id),
    )
    db.commit()
    flash("Profile updated successfully.", "success")
    return redirect(url_for("settings.index"))


@bp.route("/settings/password", methods=["POST"])
@login_required
def change_password():
    db = get_db()
    user_id = g.user["id"]

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    user = db.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None or not check_password_hash(user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("settings.index"))

    pw_err = validate_password(new_password)
    if pw_err:
        flash(pw_err, "error")
        return redirect(url_for("settings.index"))

    if new_password != confirm_password:
        flash("New passwords do not match.", "error")
        return redirect(url_for("settings.index"))

    if check_password_hash(user["password_hash"], new_password):
        flash("New password must be different from your current password.", "error")
        return redirect(url_for("settings.index"))

    db.execute(
        """
        UPDATE users
        SET password_hash = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (generate_password_hash(new_password), user_id),
    )
    db.commit()

    # Keep session logged in cleanly while rotating CSRF token
    session.pop("csrf_token", None)
    flash("Password changed successfully.", "success")
    return redirect(url_for("settings.index"))


@bp.route("/settings/preferences", methods=["POST"])
@login_required
def update_preferences():
    db = get_db()
    user_id = g.user["id"]

    currency = request.form.get("currency", "").strip().upper()
    date_format = request.form.get("date_format", "").strip()
    theme = request.form.get("theme", "").strip().lower()

    errors = []
    if currency not in CURRENCY_SYMBOLS:
        errors.append("Please select a supported currency.")
    if date_format not in DATE_FORMAT_STRFTIME:
        errors.append("Please select a supported date format.")
    if theme not in ALLOWED_THEMES:
        errors.append("Please select a supported theme.")

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("settings.index"))

    # Upsert so legacy accounts missing a user_settings row still work safely
    db.execute(
        """
        INSERT INTO user_settings (user_id, currency, date_format, theme, updated_at)
        VALUES (?, ?, ?, ?, datetime('now'))
        ON CONFLICT(user_id) DO UPDATE SET
            currency = excluded.currency,
            date_format = excluded.date_format,
            theme = excluded.theme,
            updated_at = datetime('now')
        """,
        (user_id, currency, date_format, theme),
    )
    db.commit()
    flash("Preferences saved successfully.", "success")
    return redirect(url_for("settings.index"))
