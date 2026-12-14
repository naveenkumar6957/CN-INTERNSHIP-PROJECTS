"""Application configuration loaded from environment variables."""

import os
from pathlib import Path
import tempfile

BASE_DIR = Path(__file__).resolve().parent.parent


def normalize_database_url(raw_url: str) -> str:
    """Normalize Postgres URLs for SQLAlchemy + psycopg v3, or return SQLite URI."""
    cleaned = (raw_url or "").strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


def build_engine_options(db_uri: str) -> dict:
    """Return dialect-appropriate SQLAlchemy engine options."""
    if db_uri.startswith("sqlite:"):
        return {"connect_args": {"timeout": 15, "check_same_thread": False}}
    return {"pool_pre_ping": True}


def default_sqlite_uri() -> str:
    """Use the OS temp directory so the app never writes files into the project folder."""
    db_path = Path(tempfile.gettempdir()) / "eventsync.db"
    return f"sqlite:///{db_path.as_posix()}"


class Config:
    """Base production/development configuration."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    CODE_PEPPER = os.environ.get("CODE_PEPPER", "")

    _raw_db_url = normalize_database_url(os.environ.get("DATABASE_URL", ""))
    SQLALCHEMY_DATABASE_URI = _raw_db_url or default_sqlite_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = build_engine_options(SQLALCHEMY_DATABASE_URI)

    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"

    PASS_TTL_SECONDS = int(os.environ.get("PASS_TTL_SECONDS", "60"))
    POLL_INTERVAL_MS = int(os.environ.get("POLL_INTERVAL_MS", "2000"))

    IS_VERCEL = bool(os.environ.get("VERCEL"))
    SHOW_DEMO_LOGINS = (
        os.environ.get("FLASK_ENV", "").strip().lower() == "development"
        and not IS_VERCEL
    )
    TESTING = False


class TestConfig(Config):
    """Isolated configuration for automated pytest runs."""

    TESTING = True
    SECRET_KEY = "test-secret-key-not-for-prod"
    CODE_PEPPER = "test-code-pepper-not-for-prod"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"timeout": 15, "check_same_thread": False}}
    WTF_CSRF_ENABLED = True
    SESSION_COOKIE_SECURE = False
    SHOW_DEMO_LOGINS = False
