"""SmartSpend Flask application factory."""

import os
from flask import Flask, g, jsonify, render_template, request, session

from app.config import CONFIG_BY_NAME
from app.constants import CURRENCY_SYMBOLS, DEFAULT_CURRENCY, NAV_ITEMS
from app.db import get_db, init_app as init_db_app
from app.security import generate_csrf_token, verify_csrf_token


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

    # Initialize SQLite database & CLI commands
    init_db_app(app)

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
            "SELECT id, full_name, email, created_at FROM users WHERE id = ?",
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
        currency = g.user_settings["currency"] if getattr(g, "user_settings", None) else DEFAULT_CURRENCY
        return {
            "app_name": app.config["APP_NAME"],
            "app_tagline": app.config["APP_TAGLINE"],
            "nav_items": NAV_ITEMS,
            "current_currency": currency,
            "currency_symbol": CURRENCY_SYMBOLS.get(currency, "₹"),
            "csrf_token": generate_csrf_token,
            "format_money": lambda amt: format_currency(amt, currency),
        }

    app.jinja_env.filters["money"] = lambda amt: format_currency(
        amt, g.user_settings["currency"] if getattr(g, "user_settings", None) else DEFAULT_CURRENCY
    )

    # Register blueprints
    from app.routes.auth import bp as auth_bp
    from app.routes.dashboard import bp as dashboard_bp
    from app.routes.transactions import bp as transactions_bp
    from app.routes.pages import bp as pages_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(transactions_bp)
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
