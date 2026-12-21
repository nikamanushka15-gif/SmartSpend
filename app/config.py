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


class DevelopmentConfig(Config):
    """Development configuration."""

    DEBUG = True


class ProductionConfig(Config):
    """Production configuration."""

    DEBUG = False
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "1") == "1"


class TestingConfig(Config):
    """Testing configuration using an isolated database path passed at runtime."""

    TESTING = True
    DEBUG = False
    CSRF_ENABLED = True
    SECRET_KEY = "test-secret-key-for-automated-tests-only"


CONFIG_BY_NAME = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
