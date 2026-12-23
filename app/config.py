"""Configuration classes for SmartSpend."""

import os
import secrets
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

# Base directory of the project (SmartSpent/)
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env if present
load_dotenv(BASE_DIR / ".env")


class Config:
    """Base configuration shared across environments."""

    APP_NAME = "SmartSpend"
    APP_TAGLINE = "Spend smart. Save better."

    # Keep SECRET_KEY in environment variables in production.
    # For local dev without a .env file, generate a strong random key per process.
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)

    # Optional PostgreSQL URL (e.g. Render DATABASE_URL). When unset, local SQLite is used.
    DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

    # Optional override; defaults to instance/smartspend.db for local SQLite
    DATABASE_PATH = os.getenv(
        "DATABASE_PATH",
        str(BASE_DIR / "instance" / "smartspend.db"),
    )

    # Secure session cookie defaults
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # CSRF protection toggle (always True except when explicitly disabled in unit tests)
    CSRF_ENABLED = True

    # Reject overly large form payloads (1 MB)
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024

    # Phase 4A — Gemini AI Financial Assistant (backend-only; never exposed to frontend)
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    GEMINI_TIMEOUT_MS = int(os.getenv("GEMINI_TIMEOUT_MS", "15000"))
    ASSISTANT_MAX_QUESTION_LEN = 500
    ASSISTANT_RATE_LIMIT_PER_MIN = int(os.getenv("ASSISTANT_RATE_LIMIT_PER_MIN", "10"))

    # Phase 4B — Smart Shopping (OpenStreetMap Overpass + SerpApi Google Shopping India)
    SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY", "").strip()
    OVERPASS_API_URLS = os.getenv(
        "OVERPASS_API_URLS",
        os.getenv(
            "OVERPASS_API_URL",
            "https://overpass-api.de/api/interpreter,"
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter,"
            "https://overpass.private.coffee/api/interpreter",
        ),
    ).strip()
    OVERPASS_USER_AGENT = os.getenv(
        "OVERPASS_USER_AGENT",
        "SmartSpend/1.0 (+https://github.com/smartspend; personal-finance-app)",
    ).strip()
    OVERPASS_TIMEOUT_SECONDS = int(os.getenv("OVERPASS_TIMEOUT_SECONDS", "8"))
    SHOPPING_CACHE_TTL_SECONDS = int(os.getenv("SHOPPING_CACHE_TTL_SECONDS", "1800"))
    OVERPASS_CACHE_TTL_SECONDS = int(os.getenv("OVERPASS_CACHE_TTL_SECONDS", "900"))
    SHOPPING_RATE_LIMIT_PER_MIN = int(os.getenv("SHOPPING_RATE_LIMIT_PER_MIN", "6"))

    # Phase 5 — Price Watch (reuses SerpApi cache; capped calls + secret-protected cron endpoint)
    PRICE_WATCH_CRON_SECRET = os.getenv("PRICE_WATCH_CRON_SECRET", "").strip()
    PRICE_WATCH_MAX_CHECKS_PER_RUN = int(os.getenv("PRICE_WATCH_MAX_CHECKS_PER_RUN", "10"))
    PRICE_WATCH_DAILY_USER_CAP = int(os.getenv("PRICE_WATCH_DAILY_USER_CAP", "10"))
    PRICE_WATCH_RATE_LIMIT_PER_MIN = int(os.getenv("PRICE_WATCH_RATE_LIMIT_PER_MIN", "4"))

    # Phase 4C — Meta WhatsApp Cloud API (backend-only; never exposed to frontend)
    WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()
    WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    # Business WhatsApp phone number in E.164 digits (e.g. 919876543210) for wa.me Connect button
    WHATSAPP_BUSINESS_NUMBER = os.getenv("WHATSAPP_BUSINESS_NUMBER", "").strip()
    WHATSAPP_LINK_CODE_EXPIRY_MINUTES = int(os.getenv("WHATSAPP_LINK_CODE_EXPIRY_MINUTES", "10"))
    WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v27.0").strip() or "v27.0"
    WHATSAPP_TIMEOUT_SECONDS = int(os.getenv("WHATSAPP_TIMEOUT_SECONDS", "10"))
    WHATSAPP_TEMPLATE_LANG = os.getenv("WHATSAPP_TEMPLATE_LANG", "en_US").strip() or "en_US"
    WHATSAPP_OTP_TEMPLATE_LANG = (
        os.getenv("WHATSAPP_OTP_TEMPLATE_LANG", "").strip()
        or WHATSAPP_TEMPLATE_LANG
    )
    WHATSAPP_TEMPLATE_OTP = os.getenv("WHATSAPP_TEMPLATE_OTP", "smartspend_verification_otp").strip()
    WHATSAPP_TEMPLATE_DAILY_SUMMARY = os.getenv("WHATSAPP_TEMPLATE_DAILY_SUMMARY", "smartspend_daily_summary").strip()
    WHATSAPP_TEMPLATE_BUDGET_ALERT = os.getenv("WHATSAPP_TEMPLATE_BUDGET_ALERT", "smartspend_budget_alert").strip()
    WHATSAPP_TEMPLATE_RECURRING_REMINDER = os.getenv(
        "WHATSAPP_TEMPLATE_RECURRING_REMINDER", "smartspend_recurring_reminder"
    ).strip()
    WHATSAPP_OTP_EXPIRY_MINUTES = int(os.getenv("WHATSAPP_OTP_EXPIRY_MINUTES", "10"))
    WHATSAPP_OTP_MAX_ATTEMPTS = int(os.getenv("WHATSAPP_OTP_MAX_ATTEMPTS", "5"))

    # Phase 4D — Meta WhatsApp Cloud API Webhook & Chat Assistant
    WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip()
    WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "").strip()
    WHATSAPP_CHAT_RATE_LIMIT_PER_MIN = int(os.getenv("WHATSAPP_CHAT_RATE_LIMIT_PER_MIN", "10"))
    WHATSAPP_CHAT_MAX_MESSAGE_LEN = int(os.getenv("WHATSAPP_CHAT_MAX_MESSAGE_LEN", "500"))
    WHATSAPP_CHAT_MAX_REPLY_LEN = int(os.getenv("WHATSAPP_CHAT_MAX_REPLY_LEN", "1000"))

    # Brevo HTTPS Email API (recommended on Render free plan, which blocks SMTP)
    BREVO_API_KEY = os.getenv("BREVO_API_KEY", "").strip()
    BREVO_SENDER_EMAIL = os.getenv("BREVO_SENDER_EMAIL", "").strip()
    BREVO_SENDER_NAME = os.getenv("BREVO_SENDER_NAME", "SmartSpend").strip() or "SmartSpend"
    BREVO_TIMEOUT_SECONDS = int(os.getenv("BREVO_TIMEOUT_SECONDS", "10"))

    # Phase 4C — SMTP Password Reset Email (local/non-Render fallback; one-time expiring tokens)
    SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "").strip()
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL", "").strip()
    SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "1").strip().lower() in ("1", "true", "yes")
    SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "0").strip().lower() in ("1", "true", "yes")
    SMTP_TIMEOUT_SECONDS = int(os.getenv("SMTP_TIMEOUT_SECONDS", "10"))
    PASSWORD_RESET_TOKEN_EXPIRY_MINUTES = int(os.getenv("PASSWORD_RESET_TOKEN_EXPIRY_MINUTES", "30"))
    APP_BASE_URL = os.getenv("APP_BASE_URL", "").strip().rstrip("/")


class DevelopmentConfig(Config):
    """Development configuration."""

    DEBUG = True


class ProductionConfig(Config):
    """Production configuration."""

    DEBUG = False
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "1") == "1"


class TestingConfig(Config):
    """Hermetic testing configuration (never inherits live DB or external API keys from .env)."""

    TESTING = True
    DEBUG = False
    CSRF_ENABLED = True
    DATABASE_URL = ""
    SECRET_KEY = "test-secret-key-for-automated-tests-only"
    GEMINI_API_KEY = ""
    SERPAPI_API_KEY = ""
    WHATSAPP_ACCESS_TOKEN = ""
    WHATSAPP_PHONE_NUMBER_ID = ""
    WHATSAPP_BUSINESS_NUMBER = ""
    WHATSAPP_VERIFY_TOKEN = ""
    WHATSAPP_APP_SECRET = ""
    BREVO_API_KEY = ""
    BREVO_SENDER_EMAIL = ""
    SMTP_HOST = ""
    SMTP_FROM_EMAIL = ""
    PRICE_WATCH_CRON_SECRET = ""


CONFIG_BY_NAME = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
