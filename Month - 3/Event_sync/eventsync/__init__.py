"""Application factory for EventSync - Live Workshop Check-In."""

import logging
import os
from pathlib import Path
import tempfile

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from flask_wtf.csrf import CSRFError
from sqlalchemy import event

from .config import Config, build_engine_options, normalize_database_url
from .extensions import csrf, db, login_manager, migrate
from .models import User
from .routes import api_bp, auth_bp, kiosk_bp, organizer_bp, participant_bp
from .seed import seed_demo_data


def _configure_sqlite_pragmas(app: Flask) -> None:
    """Enable WAL mode, foreign keys, and busy timeout on SQLite connections."""
    with app.app_context():
        engine = db.engine
        if engine.dialect.name != "sqlite":
            return

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA busy_timeout=15000;")
            if app.config["SQLALCHEMY_DATABASE_URI"] != "sqlite:///:memory:":
                cursor.execute("PRAGMA journal_mode=WAL;")
                cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.close()


def create_app(config_object=None) -> Flask:
    """Create and configure the Flask application."""
    if config_object is None:
        load_dotenv()

    instance_dir = Path(tempfile.gettempdir()) / "eventsync-instance"
    instance_dir.mkdir(parents=True, exist_ok=True)

    app = Flask(
        __name__,
        instance_path=str(instance_dir),
        instance_relative_config=False,
        template_folder="../templates",
        static_folder="../public/static",
        static_url_path="/static",
    )

    if config_object is not None:
        app.config.from_object(config_object)
    else:
        app.config.from_object(Config)
        # Re-read env vars after load_dotenv()
        app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", app.config.get("SECRET_KEY", ""))
        app.config["CODE_PEPPER"] = os.environ.get("CODE_PEPPER", app.config.get("CODE_PEPPER", ""))
        raw_db = os.environ.get("DATABASE_URL", "")
        if raw_db:
            norm_db = normalize_database_url(raw_db)
            app.config["SQLALCHEMY_DATABASE_URI"] = norm_db
            app.config["SQLALCHEMY_ENGINE_OPTIONS"] = build_engine_options(norm_db)
        is_vercel = bool(os.environ.get("VERCEL"))
        app.config["SHOW_DEMO_LOGINS"] = (
            os.environ.get("FLASK_ENV", "").strip().lower() == "development"
            and not is_vercel
        )

    if not app.config.get("SECRET_KEY") or not app.config.get("CODE_PEPPER"):
        raise RuntimeError(
            "SECRET_KEY and CODE_PEPPER must be set in environment variables or .env file."
        )

    # Configure safe logging (never log secrets or passwords)
    if not app.logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("[%(asctime)s] %(levelname)s in %(module)s: %(message)s")
        )
        app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    _configure_sqlite_pragmas(app)

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Unauthorized", "message": "Authentication required."}), 401
        from flask import redirect, url_for

        return redirect(url_for("auth.login"))

    app.register_blueprint(auth_bp)
    app.register_blueprint(participant_bp)
    app.register_blueprint(kiosk_bp)
    app.register_blueprint(organizer_bp)
    app.register_blueprint(api_bp)

    @app.context_processor
    def inject_globals():
        return {
            "app_title": "EventSync - Live Workshop Check-In",
            "poll_interval_ms": app.config.get("POLL_INTERVAL_MS", 2000),
            "pass_ttl_seconds": app.config.get("PASS_TTL_SECONDS", 60),
            "show_demo_logins": app.config.get("SHOW_DEMO_LOGINS", False),
        }

    def _error_response(status_code: int, heading: str, message: str):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": heading, "message": message}), status_code
        return (
            render_template(
                "errors/error.html",
                status_code=status_code,
                heading=heading,
                message=message,
            ),
            status_code,
        )

    @app.errorhandler(CSRFError)
    def handle_csrf_error(err):
        app.logger.warning("CSRF validation blocked on %s", request.path)
        return _error_response(
            400,
            "Security Token Missing or Expired",
            "Your form security token (CSRF) was missing or expired. Refresh the page and try again.",
        )

    @app.errorhandler(400)
    def handle_400(err):
        return _error_response(400, "Invalid Request", "The request parameters could not be validated.")

    @app.errorhandler(403)
    def handle_403(err):
        return _error_response(
            403,
            "Clearance Denied",
            "You do not have permission to access this Boarding Gate terminal.",
        )

    @app.errorhandler(404)
    def handle_404(err):
        return _error_response(404, "Gate Not Found", "The requested workshop gate or page does not exist.")

    @app.errorhandler(500)
    def handle_500(err):
        db.session.rollback()
        app.logger.exception("Unhandled server error on %s", request.path)
        return _error_response(
            500,
            "Terminal Temporarily Unavailable",
            "An unexpected error occurred and the transaction was safely rolled back.",
        )

    @app.cli.command("seed-demo")
    def seed_demo_command():
        """Seed synthetic demo accounts, sessions, and initial check-in."""
        result = seed_demo_data()
        print(f"Seed complete: {result}")

    return app
