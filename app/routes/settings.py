"""Settings routes: profile, password change, preferences, and WhatsApp Cloud API linking."""

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app.constants import ALLOWED_THEMES, CURRENCY_SYMBOLS, DATE_FORMATS, DATE_FORMAT_STRFTIME, THEMES
from app.db import get_db
from app.security import login_required, validate_email, validate_password
from app.services.email_service import get_email_provider, is_email_configured
from app.services.whatsapp import (
    confirm_phone_verification,
    create_whatsapp_link_code,
    disconnect_whatsapp,
    get_recent_deliveries,
    get_whatsapp_preferences,
    is_connect_link_configured,
    is_webhook_configured,
    is_whatsapp_configured,
    send_daily_summary_for_user,
    start_phone_verification,
    update_whatsapp_preferences,
)

bp = Blueprint("settings", __name__)


@bp.route("/settings")
@login_required
def index():
    db = get_db()
    user_id = g.user["id"]
    wa_connected = is_whatsapp_configured(current_app.config)
    wa_prefs = get_whatsapp_preferences(db, user_id)
    smtp_connected = is_email_configured(current_app.config)
    email_provider = get_email_provider(current_app.config)

    # Clear pending wa.me banner from session once expired or once user completes linking
    wa_connect_link = session.get("wa_connect_link")
    if wa_connect_link:
        from datetime import datetime, timezone

        try:
            exp = datetime.fromisoformat(str(wa_connect_link.get("expires_at", "")))
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            is_expired = exp <= datetime.now(timezone.utc)
        except ValueError:
            is_expired = True
        if is_expired or (wa_prefs["is_verified"] and wa_prefs["opted_in"]):
            session.pop("wa_connect_link", None)
            wa_connect_link = None

    return render_template(
        "settings/index.html",
        active_nav="settings",
        page_title="Settings",
        page_subtitle="Manage your profile, security, currency, date format, theme, and WhatsApp alerts",
        currencies=CURRENCY_SYMBOLS,
        date_formats=DATE_FORMATS,
        themes=THEMES,
        user_settings=g.user_settings,
        wa_connected=wa_connected,
        wa_business_configured=is_connect_link_configured(current_app.config),
        wa_connect_link=wa_connect_link,
        wa_webhook_connected=is_webhook_configured(current_app.config),
        wa_api_version=current_app.config.get("WHATSAPP_API_VERSION", "v27.0"),
        wa_prefs=wa_prefs,
        wa_deliveries=get_recent_deliveries(db, user_id, limit=10),
        smtp_connected=smtp_connected,
        email_provider=email_provider,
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


@bp.route("/settings/whatsapp/verify-request", methods=["POST"])
@login_required
def whatsapp_verify_request():
    if bool(g.user["is_demo"]):
        flash("WhatsApp verification is disabled in demo accounts.", "warning")
        return redirect(url_for("settings.index") + "#whatsapp-section")
    raw_phone = request.form.get("phone_number", "").strip()
    result = start_phone_verification(get_db(), g.user["id"], raw_phone, current_app.config)
    if result["ok"]:
        flash(
            f"Verification code sent via WhatsApp to {result['phone_masked']} "
            f"(expires in {result['expires_minutes']} minutes).",
            "success",
        )
    else:
        flash(result["error"], "warning" if result.get("status") == "not_connected" else "error")
    return redirect(url_for("settings.index") + "#whatsapp-section")


@bp.route("/settings/whatsapp/verify-confirm", methods=["POST"])
@login_required
def whatsapp_verify_confirm():
    code = request.form.get("otp_code", "").strip()
    result = confirm_phone_verification(get_db(), g.user["id"], code, current_app.config)
    if result["ok"]:
        flash("WhatsApp number verified! Review opt-in and alert preferences below.", "success")
    else:
        flash(result["error"], "error")
    return redirect(url_for("settings.index") + "#whatsapp-section")


@bp.route("/settings/whatsapp/preferences", methods=["POST"])
@login_required
def whatsapp_save_preferences():
    if bool(g.user["is_demo"]):
        flash("WhatsApp alerts are disabled in demo accounts.", "warning")
        return redirect(url_for("settings.index") + "#whatsapp-section")
    result = update_whatsapp_preferences(
        get_db(),
        user_id=g.user["id"],
        opted_in=request.form.get("opted_in") == "on",
        daily_summary=request.form.get("daily_summary") == "on",
        budget_80=request.form.get("budget_80") == "on",
        budget_exceeded=request.form.get("budget_exceeded") == "on",
        recurring_reminder=request.form.get("recurring_reminder") == "on",
    )
    if result["ok"]:
        flash("WhatsApp notification preferences saved.", "success")
    else:
        flash(result["error"], "error")
    return redirect(url_for("settings.index") + "#whatsapp-section")


@bp.route("/settings/whatsapp/daily-summary", methods=["POST"])
@login_required
def whatsapp_send_daily_summary():
    if bool(g.user["is_demo"]):
        flash("WhatsApp messages are disabled in demo accounts.", "warning")
        return redirect(url_for("settings.index") + "#whatsapp-section")
    result = send_daily_summary_for_user(get_db(), g.user["id"], config=current_app.config)
    if result["ok"]:
        flash("Today's WhatsApp daily summary was sent successfully.", "success")
    else:
        status = result.get("status")
        tone = "warning" if status in ("not_connected", "skipped", "duplicate") else "error"
        flash(result.get("error") or "Could not send daily summary.", tone)
    return redirect(url_for("settings.index") + "#whatsapp-section")


@bp.route("/settings/whatsapp/connect-link", methods=["POST"])
@login_required
def whatsapp_connect_link():
    if bool(g.user["is_demo"]):
        flash("WhatsApp linking is disabled in demo accounts.", "warning")
        return redirect(url_for("settings.index") + "#whatsapp-section")
    result = create_whatsapp_link_code(get_db(), g.user["id"], current_app.config)
    if result["ok"]:
        session["wa_connect_link"] = {
            "code": result["code"],
            "prefill_text": result["prefill_text"],
            "wa_me_url": result["wa_me_url"],
            "expires_minutes": result["expires_minutes"],
            "expires_at": result["expires_at"],
        }
        flash(
            f"One-time link code generated (expires in {result['expires_minutes']} minutes). "
            "Tap Open WhatsApp and send the pre-filled message to link and opt in.",
            "success",
        )
    else:
        session.pop("wa_connect_link", None)
        flash(result["error"], "warning" if result.get("status") == "not_connected" else "error")
    return redirect(url_for("settings.index") + "#whatsapp-section")


@bp.route("/settings/whatsapp/disconnect", methods=["POST"])
@login_required
def whatsapp_disconnect():
    session.pop("wa_connect_link", None)
    disconnect_whatsapp(get_db(), g.user["id"])
    flash("WhatsApp number disconnected and all alerts disabled.", "info")
    return redirect(url_for("settings.index") + "#whatsapp-section")
