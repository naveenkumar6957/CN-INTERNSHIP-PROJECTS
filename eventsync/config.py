"""Application configuration loaded from environment variables."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class Config:
    """Base production/development configuration."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    CODE_PEPPER = os.environ.get("CODE_PEPPER", "")

    _raw_db_url = os.environ.get("DATABASE_URL", "")
    if _raw_db_url:
        SQLALCHEMY_DATABASE_URI = _raw_db_url
    else:
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{(BASE_DIR / 'instance' / 'eventsync.db').as_posix()}"

    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {"timeout": 15, "check_same_thread": False},
    }

    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"

    PASS_TTL_SECONDS = int(os.environ.get("PASS_TTL_SECONDS", "60"))
    POLL_INTERVAL_MS = int(os.environ.get("POLL_INTERVAL_MS", "2000"))
    TESTING = False


class TestConfig(Config):
    """Isolated configuration for automated pytest runs."""

    TESTING = True
    SECRET_KEY = "test-secret-key-not-for-prod"
    CODE_PEPPER = "test-code-pepper-not-for-prod"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = True
    SESSION_COOKIE_SECURE = False
