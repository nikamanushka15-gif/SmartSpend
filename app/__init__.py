"""SmartSpend Flask application factory."""

import os
from datetime import datetime, timedelta, timezone
from flask import Flask, g, jsonify, render_template, request, session

try:
    from zoneinfo import ZoneInfo

    IST_TZ = ZoneInfo("Asia/Kolkata")
except Exception:
    IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")

from app.config import CONFIG_BY_NAME
from app.constants import (
    ALLOWED_THEMES,
    CURRENCY_SYMBOLS,
    DATE_FORMAT_STRFTIME,
    DEFAULT_CURRENCY,
    NAV_ITEMS,
)
from app.db import get_db, init_app as init_db_app
from app.security import generate_csrf_token, verify_csrf_token
from app.services.notifications import get_unread_count


def _compute_static_version(app: Flask) -> str:
    """Return a short cache-busting version based on stylesheet/script modification times."""
    static_dir = os.path.join(app.root_path, "static")
    latest = 0
    for rel in (
        "css/style.css",
        "css/landing.css",
        "js/app.js",
        "js/transactions.js",
        "js/dashboard.js",
        "js/budgets.js",
        "js/savings.js",
        "js/analytics.js",
        "js/recurring.js",
        "js/splits.js",
        "js/assistant.js",
        "js/shopping.js",
        "js/import_scan.js",
    ):
        full = os.path.join(static_dir, rel)
        try:
            latest = max(latest, int(os.path.getmtime(full)))
        except OSError:
            continue
    return str(latest or 1)


def format_date_value(raw_date: str, format_code: str = "YYYY-MM-DD") -> str:
    """Format an ISO YYYY-MM-DD date string using the user's preferred format."""
    if not raw_date:
        return ""
    value = str(raw_date)[:10]
    strftime_fmt = DATE_FORMAT_STRFTIME.get(format_code, "%Y-%m-%d")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return value
    return parsed.strftime(strftime_fmt)


def format_utc_to_ist(raw_dt: str, format_code: str = "YYYY-MM-DD") -> str:
    """Convert a UTC timestamp from SQLite into IST (Asia/Kolkata) for display."""
    if not raw_dt:
        return ""
    text = str(raw_dt).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return str(raw_dt)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    ist_dt = parsed.astimezone(IST_TZ)
    strftime_fmt = DATE_FORMAT_STRFTIME.get(format_code, "%Y-%m-%d")
    return f"{ist_dt.strftime(strftime_fmt)} · {ist_dt.strftime('%I:%M %p')} IST"


def format_currency(amount: float, currency_code: str = DEFAULT_CURRENCY) -> str:
    """Format a number with currency symbol and Indian/international readability."""
    symbol = CURRENCY_SYMBOLS.get(currency_code, "₹")
    try:
        val = float(amount or 0)
    except (TypeError, ValueError):
        val = 0.0

    sign = "-" if val < 0 else ""
    abs_val = abs(val)
    return f"{sign}{symbol}{abs_val:,.2f}"


def create_app(config_name: str | None = None, config_overrides: dict | None = None) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__, instance_relative_config=True)

    env_name = config_name or os.getenv("FLASK_ENV", "development")
    config_cls = CONFIG_BY_NAME.get(env_name, CONFIG_BY_NAME["development"])
    app.config.from_object(config_cls)

    if config_overrides:
        app.config.update(config_overrides)

    if env_name == "production":
        import logging
        from werkzeug.middleware.proxy_fix import ProxyFix

        # Honor Render's reverse-proxy X-Forwarded-Proto / Host headers for HTTPS URLs & secure cookies
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
        if not os.getenv("SECRET_KEY") and not app.config.get("TESTING"):
            logging.getLogger(__name__).warning(
                "SECRET_KEY environment variable is not set in production; sessions will reset on restart."
            )

    # Initialize database (PostgreSQL via DATABASE_URL, or local SQLite) & CLI commands
    init_db_app(app)

    @app.cli.command("send-daily-summaries")
    def send_daily_summaries_command():
        """CLI command: flask send-daily-summaries (dispatch opted-in WhatsApp summaries)."""
        from app.services.whatsapp import send_daily_summaries_for_all_opted_in

        result = send_daily_summaries_for_all_opted_in(get_db(), app.config)
        print(f"WhatsApp daily summary dispatch: {result}")

    @app.cli.command("cleanup-demos")
    def cleanup_demos_command():
        """CLI command: flask cleanup-demos (remove stale demo accounts older than 24h)."""
        from app.services.demo import cleanup_stale_demo_accounts

        removed = cleanup_stale_demo_accounts(get_db(), max_age_hours=24)
        print(f"Removed {removed} stale demo account(s).")

    # Load logged-in user before each request
    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
            g.user_settings = {"currency": DEFAULT_CURRENCY, "date_format": "YYYY-MM-DD", "theme": "dark"}
            return

        db = get_db()
        user = db.execute(
            "SELECT id, full_name, email, created_at, COALESCE(is_demo, 0) AS is_demo FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

        if user is None:
            session.clear()
            g.user = None
            g.user_settings = {"currency": DEFAULT_CURRENCY, "date_format": "YYYY-MM-DD", "theme": "dark"}
            return

        g.user = user
        settings = db.execute(
            "SELECT currency, date_format, theme FROM user_settings WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        g.user_settings = dict(settings) if settings else {
            "currency": DEFAULT_CURRENCY,
            "date_format": "YYYY-MM-DD",
            "theme": "dark",
        }

    # Verify CSRF tokens on all state-changing requests
    @app.before_request
    def check_csrf():
        # Skip static assets
        if request.endpoint == "static":
            return
        verify_csrf_token()

    # Add baseline security headers
    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    # Template helpers & globals
    @app.context_processor
    def inject_template_globals():
        settings = getattr(g, "user_settings", None) or {}
        currency = settings.get("currency", DEFAULT_CURRENCY)
        date_format = settings.get("date_format", "YYYY-MM-DD")
        theme = settings.get("theme", "dark")
        if theme not in ALLOWED_THEMES:
            theme = "dark"
        unread_count = 0
        if getattr(g, "user", None) is not None:
            unread_count = get_unread_count(get_db(), g.user["id"])

        return {
            "app_name": app.config["APP_NAME"],
            "app_tagline": app.config["APP_TAGLINE"],
            "nav_items": NAV_ITEMS,
            "current_currency": currency,
            "current_date_format": date_format,
            "current_theme": theme,
            "unread_notifications_count": unread_count,
            "currency_symbol": CURRENCY_SYMBOLS.get(currency, "₹"),
            "csrf_token": generate_csrf_token,
            "format_money": lambda amt: format_currency(amt, currency),
            "static_version": _compute_static_version(app),
        }

    app.jinja_env.filters["money"] = lambda amt: format_currency(
        amt, g.user_settings["currency"] if getattr(g, "user_settings", None) else DEFAULT_CURRENCY
    )
    app.jinja_env.filters["fmt_date"] = lambda raw: format_date_value(
        raw, g.user_settings.get("date_format", "YYYY-MM-DD") if getattr(g, "user_settings", None) else "YYYY-MM-DD"
    )
    app.jinja_env.filters["fmt_datetime_ist"] = lambda raw: format_utc_to_ist(
        raw, g.user_settings.get("date_format", "YYYY-MM-DD") if getattr(g, "user_settings", None) else "YYYY-MM-DD"
    )

    # Register blueprints
    from app.routes.auth import bp as auth_bp
    from app.routes.dashboard import bp as dashboard_bp
    from app.routes.transactions import bp as transactions_bp
    from app.routes.budgets import bp as budgets_bp
    from app.routes.savings import bp as savings_bp
    from app.routes.analytics import bp as analytics_bp
    from app.routes.recurring import bp as recurring_bp
    from app.routes.splits import bp as splits_bp
    from app.routes.calendar import bp as calendar_bp
    from app.routes.reports import bp as reports_bp
    from app.routes.assistant import bp as assistant_bp
    from app.routes.shopping import bp as shopping_bp
    from app.routes.notifications import bp as notifications_bp
    from app.routes.settings import bp as settings_bp
    from app.routes.webhooks import bp as webhooks_bp
    from app.routes.pages import bp as pages_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(transactions_bp)
    app.register_blueprint(budgets_bp)
    app.register_blueprint(savings_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(recurring_bp)
    app.register_blueprint(splits_bp)
    app.register_blueprint(calendar_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(assistant_bp)
    app.register_blueprint(shopping_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(webhooks_bp)
    app.register_blueprint(pages_bp)

    # Error handlers (never expose internal stack traces or sensitive details)
    @app.errorhandler(403)
    def forbidden(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": error.description or "Forbidden."}), 403
        return render_template("errors/error.html", code=403, title="Access Denied", message=error.description or "You do not have permission to perform this action."), 403

    @app.errorhandler(404)
    def not_found(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found."}), 404
        return render_template("errors/error.html", code=404, title="Page Not Found", message="The page you are looking for does not exist."), 404

    @app.errorhandler(500)
    def server_error(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "An unexpected error occurred."}), 500
        return render_template("errors/error.html", code=500, title="Something Went Wrong", message="An unexpected server error occurred. Please try again."), 500

    return app
