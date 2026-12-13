"""Pytest fixtures for EventSync - Live Workshop Check-In."""

import re
import threading
from wsgiref.simple_server import make_server

import pytest
from waitress import create_server

from eventsync import create_app
from eventsync.config import TestConfig
from eventsync.extensions import db
from eventsync.seed import seed_demo_data


@pytest.fixture()
def app():
    """Create an isolated in-memory Flask app for unit/integration tests."""
    application = create_app(TestConfig)
    with application.app_context():
        db.create_all()
        seed_demo_data()
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def extract_csrf(html_bytes: bytes) -> str:
    """Extract CSRF token from rendered HTML form or meta tag."""
    text = html_bytes.decode("utf-8", errors="ignore")
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', text)
    if m:
        return m.group(1)
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', text)
    if m:
        return m.group(1)
    raise AssertionError("CSRF token not found in response HTML")


def login_as(client, identifier: str, password: str) -> str:
    """Authenticate test client via /auth/login and return current CSRF token."""
    resp = client.get("/auth/login")
    token = extract_csrf(resp.data)
    post_resp = client.post(
        "/auth/login",
        data={"csrf_token": token, "identifier": identifier, "password": password},
        follow_redirects=True,
    )
    assert post_resp.status_code == 200
    return extract_csrf(post_resp.data)


@pytest.fixture()
def live_wal_server(tmp_path):
    """Run a real multi-threaded Waitress WSGI server backed by SQLite WAL on disk."""
    db_file = tmp_path / "wal_concurrency.db"

    class LiveWalConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_file.as_posix()}"

    application = create_app(LiveWalConfig)
    with application.app_context():
        db.create_all()
        seed_demo_data()

    server = create_server(application, host="127.0.0.1", port=0, threads=6)
    port = server.effective_port
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    try:
        yield {
            "app": application,
            "base_url": f"http://127.0.0.1:{port}",
            "db_file": db_file,
        }
    finally:
        server.close()
        with application.app_context():
            db.session.remove()
            db.engine.dispose()
