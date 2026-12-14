"""Comprehensive automated tests for EventSync - Live Workshop Check-In."""

from datetime import timedelta
import threading

import requests

from eventsync.extensions import db
from eventsync.models import (
    AuditEntry,
    Capacity,
    Checkin,
    ParticipantCode,
    Registration,
    Session,
    User,
    utcnow,
)
from eventsync.security import hash_pass_code, next_public_id
from eventsync.services import perform_checkin
from tests.conftest import extract_csrf, login_as


def _issue_api_pass(client, session_id: int, csrf_token: str) -> str:
    resp = client.post(
        "/api/sessions/register",
        json={"session_id": session_id},
        headers={"X-CSRFToken": csrf_token},
    )
    assert resp.status_code == 201
    return resp.get_json()["pass"]["raw_code"]


def test_role_login_register_and_password_hashing(app, client):
    """T-01: Self-registration forces participant role, hashes password, and routes by role."""
    reg_page = client.get("/auth/register")
    csrf = extract_csrf(reg_page.data)
    res = client.post(
        "/auth/register",
        data={
            "csrf_token": csrf,
            "display_name": "Priya Nair",
            "campus_code": "STU-2026-099",
            "email": "priya.nair@eventsync.local",
            "password": "StrongPassword99!",
        },
        follow_redirects=False,
    )
    assert res.status_code == 302
    assert "/participant/pass" in res.headers["Location"]

    with app.app_context():
        user = User.query.filter_by(campus_code="STU-2026-099").first()
        assert user is not None
        assert user.role == "participant"
        assert user.password_hash != "StrongPassword99!"
        assert user.check_password("StrongPassword99!")


def test_happy_path_register_pass_checkin_and_reconciliation(app, client):
    """T-02: End-to-end register -> hashed 60s code -> kiosk scan -> reconciled count & audit."""
    with app.app_context():
        ws101 = Session.query.filter_by(code="WS-101").first()
        ws101_id = ws101.id

    # Participant signs in and registers for WS-101
    p_csrf = login_as(client, "STU-2026-041", "PartPass123!")
    raw_code = _issue_api_pass(client, ws101_id, p_csrf)

    # DB must never contain plaintext code
    with app.app_context():
        latest = (
            ParticipantCode.query.filter_by(session_id=ws101_id)
            .order_by(ParticipantCode.id.desc())
            .first()
        )
        assert latest.code_hash == hash_pass_code(raw_code, app.config["CODE_PEPPER"])
        assert raw_code not in latest.code_hash

    # Volunteer signs in on a second client and scans the code
    v_client = app.test_client()
    v_csrf = login_as(v_client, "VOL-GATE-01", "VolPass123!")
    chk_res = v_client.post(
        "/api/checkins",
        json={"session_id": ws101_id, "code": raw_code},
        headers={"X-CSRFToken": v_csrf},
    )
    assert chk_res.status_code == 201
    payload = chk_res.get_json()
    assert payload["status_code"] == "BOARDED"
    assert payload["checked_in_count"] == 2  # Kabir (seeded #1) + Ananya (#2)

    # Organizer live summary reconciles exact unique check-ins
    o_client = app.test_client()
    login_as(o_client, "ORG-LEAD-01", "OrgPass123!")
    summary_res = o_client.get(f"/api/sessions/summary?session_id={ws101_id}")
    assert summary_res.status_code == 200
    card = summary_res.get_json()["sessions"][0]
    assert card["checked_in_count"] == card["unique_checkins_count"] == 2


def test_expired_code_20_seconds_ago_rejected(app):
    """T-03 / CP-5: Code expired 20 seconds ago via server UTC is rejected with 410 & audited."""
    with app.app_context():
        ws101 = Session.query.filter_by(code="WS-101").first()
        ananya = User.query.filter_by(campus_code="STU-2026-041").first()
        db.session.add(
            Registration(
                public_id=next_public_id("REG", Registration),
                participant_id=ananya.id,
                session_id=ws101.id,
                status="REGISTERED",
                registered_at=utcnow() - timedelta(minutes=5),
            )
        )
        expired_raw = "EXP20S"
        now = utcnow()
        db.session.add(
            ParticipantCode(
                public_id=next_public_id("PASS", ParticipantCode),
                participant_id=ananya.id,
                session_id=ws101.id,
                code_hash=hash_pass_code(expired_raw, app.config["CODE_PEPPER"]),
                issued_at=now - timedelta(seconds=80),
                expires_at=now - timedelta(seconds=20),
                revoked=False,
            )
        )
        db.session.commit()
        ws101_id = ws101.id
        before_count = ws101.capacity.checked_in_count

    v_client = app.test_client()
    v_csrf = login_as(v_client, "VOL-GATE-02", "VolPass123!")
    res = v_client.post(
        "/api/checkins",
        json={"session_id": ws101_id, "code": expired_raw},
        headers={"X-CSRFToken": v_csrf},
    )
    assert res.status_code == 410
    data = res.get_json()
    assert data["status_code"] == "DENIED_EXPIRED"
    assert "expired" in data["message"].lower()

    with app.app_context():
        cap = Capacity.query.filter_by(session_id=ws101_id).first()
        assert cap.checked_in_count == before_count
        audit = AuditEntry.query.order_by(AuditEntry.id.desc()).first()
        assert audit.result == "REJECTED_EXPIRED"
        assert "EXPIRED_20S_AGO" in audit.new_state


def test_double_scan_is_idempotent(app, client):
    """T-04: Scanning the same participant twice returns ALREADY_CHECKED_IN and adds 0 count."""
    with app.app_context():
        ws101_id = Session.query.filter_by(code="WS-101").first().id

    p_csrf = login_as(client, "STU-2026-043", "PartPass123!")  # Diya
    raw_code = _issue_api_pass(client, ws101_id, p_csrf)

    v_client = app.test_client()
    v_csrf = login_as(v_client, "VOL-GATE-01", "VolPass123!")
    first = v_client.post(
        "/api/checkins",
        json={"session_id": ws101_id, "code": raw_code},
        headers={"X-CSRFToken": v_csrf},
    )
    assert first.status_code == 201
    assert first.get_json()["checked_in_count"] == 2

    second = v_client.post(
        "/api/checkins",
        json={"session_id": ws101_id, "code": raw_code},
        headers={"X-CSRFToken": v_csrf},
    )
    assert second.status_code == 200
    sec_data = second.get_json()
    assert sec_data["status_code"] == "ALREADY_CHECKED_IN"
    assert sec_data["checked_in_count"] == 2

    with app.app_context():
        assert Checkin.query.filter_by(session_id=ws101_id).count() == 2


def test_invalid_and_closed_session_rejected(app):
    """T-05: Non-existent session and CLOSED session (WS-103) reject check-in attempts."""
    with app.app_context():
        ws103 = Session.query.filter_by(code="WS-103").first()
        ws103_id = ws103.id

    v_client = app.test_client()
    v_csrf = login_as(v_client, "VOL-GATE-01", "VolPass123!")

    missing_res = v_client.post(
        "/api/checkins",
        json={"session_id": 99999, "code": "AAAAAA"},
        headers={"X-CSRFToken": v_csrf},
    )
    assert missing_res.status_code == 404
    assert missing_res.get_json()["status_code"] == "DENIED_INVALID_SESSION"

    closed_res = v_client.post(
        "/api/checkins",
        json={"session_id": ws103_id, "code": "AAAAAA"},
        headers={"X-CSRFToken": v_csrf},
    )
    assert closed_res.status_code == 400
    assert closed_res.get_json()["status_code"] == "DENIED_SESSION_CLOSED"


def test_revoked_code_rejected(app, client):
    """T-06: Rotating or revoking a pass invalidates the old code immediately."""
    with app.app_context():
        ws101_id = Session.query.filter_by(code="WS-101").first().id

    p_csrf = login_as(client, "STU-2026-041", "PartPass123!")
    first_code = _issue_api_pass(client, ws101_id, p_csrf)

    # Rotate pass -> revokes first_code
    rot_res = client.post(
        "/participant/pass/rotate",
        data={"csrf_token": p_csrf, "session_id": ws101_id},
        follow_redirects=True,
    )
    assert rot_res.status_code == 200

    v_client = app.test_client()
    v_csrf = login_as(v_client, "VOL-GATE-01", "VolPass123!")
    scan_old = v_client.post(
        "/api/checkins",
        json={"session_id": ws101_id, "code": first_code},
        headers={"X-CSRFToken": v_csrf},
    )
    assert scan_old.status_code == 409
    assert scan_old.get_json()["status_code"] == "DENIED_REVOKED"


def test_full_session_enforces_max_seats(app):
    """T-07: Session WS-102 (max_seats=2) rejects the 3rd distinct participant."""
    with app.app_context():
        ws102_id = Session.query.filter_by(code="WS-102").first().id

    codes = []
    for stu in ["STU-2026-041", "STU-2026-044", "STU-2026-045"]:
        pc = app.test_client()
        p_csrf = login_as(pc, stu, "PartPass123!")
        codes.append(_issue_api_pass(pc, ws102_id, p_csrf))

    v_client = app.test_client()
    v_csrf = login_as(v_client, "VOL-GATE-01", "VolPass123!")

    r1 = v_client.post("/api/checkins", json={"session_id": ws102_id, "code": codes[0]}, headers={"X-CSRFToken": v_csrf})
    r2 = v_client.post("/api/checkins", json={"session_id": ws102_id, "code": codes[1]}, headers={"X-CSRFToken": v_csrf})
    r3 = v_client.post("/api/checkins", json={"session_id": ws102_id, "code": codes[2]}, headers={"X-CSRFToken": v_csrf})

    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r3.status_code == 409
    assert r3.get_json()["status_code"] == "DENIED_FULL"

    with app.app_context():
        cap = Capacity.query.filter_by(session_id=ws102_id).first()
        assert cap.checked_in_count == 2
        assert Checkin.query.filter_by(session_id=ws102_id).count() == 2


def test_unauthorized_direct_url_and_api_access_blocked(app):
    """T-08: Direct URL/API calls by lower-privilege roles return 403 and log AUTH_DENIED."""
    p_client = app.test_client()
    p_csrf = login_as(p_client, "STU-2026-041", "PartPass123!")

    assert p_client.get("/kiosk").status_code == 403
    assert p_client.get("/organizer/dashboard").status_code == 403
    assert p_client.get("/organizer/sessions").status_code == 403
    assert p_client.get("/organizer/audit").status_code == 403
    assert p_client.post("/api/checkins", json={"session_id": 1, "code": "ABCDEF"}, headers={"X-CSRFToken": p_csrf}).status_code == 403

    v_client = app.test_client()
    login_as(v_client, "VOL-GATE-01", "VolPass123!")
    assert v_client.get("/organizer/dashboard").status_code == 403
    assert v_client.get("/organizer/audit").status_code == 403

    with app.app_context():
        denied_count = AuditEntry.query.filter_by(result="REJECTED_UNAUTHORIZED").count()
        assert denied_count >= 7


def test_csrf_protection_enforced(app):
    """T-09: POST requests without valid CSRF token are rejected with 400."""
    v_client = app.test_client()
    login_as(v_client, "VOL-GATE-01", "VolPass123!")
    res = v_client.post("/api/checkins", json={"session_id": 1, "code": "ABCDEF"})
    assert res.status_code == 400


def test_transaction_rollback_on_failure(app):
    """T-10: Database error before commit rolls back Capacity and Checkin atomically."""
    with app.app_context():
        ws101_id = Session.query.filter_by(code="WS-101").first().id
        before_cap = Capacity.query.filter_by(session_id=ws101_id).first().checked_in_count
        before_chk = Checkin.query.filter_by(session_id=ws101_id).count()

    p_client = app.test_client()
    p_csrf = login_as(p_client, "STU-2026-041", "PartPass123!")
    raw_code = _issue_api_pass(p_client, ws101_id, p_csrf)

    with app.app_context():
        vol = User.query.filter_by(campus_code="VOL-GATE-01").first()
        outcome = perform_checkin(
            vol, ws101_id, raw_code, simulate_failure_before_commit=True
        )
        assert outcome.ok is False
        assert outcome.status_code == "DENIED_TRANSACTION_ROLLED_BACK"

        after_cap = Capacity.query.filter_by(session_id=ws101_id).first().checked_in_count
        after_chk = Checkin.query.filter_by(session_id=ws101_id).count()
        assert after_cap == before_cap
        assert after_chk == before_chk


def _http_login(base_url: str, identifier: str, password: str) -> tuple[requests.Session, str]:
    sess = requests.Session()
    r = sess.get(f"{base_url}/auth/login", timeout=5)
    csrf = extract_csrf(r.content)
    r2 = sess.post(
        f"{base_url}/auth/login",
        data={"csrf_token": csrf, "identifier": identifier, "password": password},
        timeout=5,
    )
    assert r2.status_code == 200
    return sess, extract_csrf(r2.content)


def test_concurrent_same_participant_two_kiosks_wal(live_wal_server):
    """T-11: Two real parallel HTTP kiosks submit the SAME check-in simultaneously."""
    base_url = live_wal_server["base_url"]
    app = live_wal_server["app"]

    with app.app_context():
        ws101_id = Session.query.filter_by(code="WS-101").first().id

    p_sess, p_csrf = _http_login(base_url, "STU-2026-041", "PartPass123!")
    reg = p_sess.post(
        f"{base_url}/api/sessions/register",
        json={"session_id": ws101_id},
        headers={"X-CSRFToken": p_csrf},
        timeout=5,
    )
    assert reg.status_code == 201
    raw_code = reg.json()["pass"]["raw_code"]

    v1_sess, v1_csrf = _http_login(base_url, "VOL-GATE-01", "VolPass123!")
    v2_sess, v2_csrf = _http_login(base_url, "VOL-GATE-02", "VolPass123!")

    barrier = threading.Barrier(2)
    results = []
    lock = threading.Lock()

    def worker(http_sess, csrf):
        barrier.wait(timeout=5)
        resp = http_sess.post(
            f"{base_url}/api/checkins",
            json={"session_id": ws101_id, "code": raw_code},
            headers={"X-CSRFToken": csrf},
            timeout=10,
        )
        with lock:
            results.append((resp.status_code, resp.json()))

    t1 = threading.Thread(target=worker, args=(v1_sess, v1_csrf))
    t2 = threading.Thread(target=worker, args=(v2_sess, v2_csrf))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert len(results) == 2
    status_codes = sorted(r[1]["status_code"] for r in results)
    assert status_codes == ["ALREADY_CHECKED_IN", "BOARDED"]

    with app.app_context():
        cap = Capacity.query.filter_by(session_id=ws101_id).first()
        assert cap.checked_in_count == 2  # Seeded Kabir (#1) + Ananya (#2)
        assert Checkin.query.filter_by(session_id=ws101_id).count() == 2


def test_concurrent_last_seat_race_two_kiosks_wal(live_wal_server):
    """T-12: Two real parallel HTTP kiosks race two different participants for the last 1 seat."""
    base_url = live_wal_server["base_url"]
    app = live_wal_server["app"]

    with app.app_context():
        ws102_id = Session.query.filter_by(code="WS-102").first().id  # max_seats=2

    # Take seat #1 first, leaving exactly 1 seat open
    p1_sess, p1_csrf = _http_login(base_url, "STU-2026-041", "PartPass123!")
    c1 = p1_sess.post(
        f"{base_url}/api/sessions/register",
        json={"session_id": ws102_id},
        headers={"X-CSRFToken": p1_csrf},
        timeout=5,
    ).json()["pass"]["raw_code"]

    v1_sess, v1_csrf = _http_login(base_url, "VOL-GATE-01", "VolPass123!")
    v2_sess, v2_csrf = _http_login(base_url, "VOL-GATE-02", "VolPass123!")
    seat1 = v1_sess.post(
        f"{base_url}/api/checkins",
        json={"session_id": ws102_id, "code": c1},
        headers={"X-CSRFToken": v1_csrf},
        timeout=5,
    )
    assert seat1.status_code == 201

    # Issue valid codes for Vikram (044) and Sana (045) for the final seat (#2)
    p2_sess, p2_csrf = _http_login(base_url, "STU-2026-044", "PartPass123!")
    c2 = p2_sess.post(
        f"{base_url}/api/sessions/register",
        json={"session_id": ws102_id},
        headers={"X-CSRFToken": p2_csrf},
        timeout=5,
    ).json()["pass"]["raw_code"]

    p3_sess, p3_csrf = _http_login(base_url, "STU-2026-045", "PartPass123!")
    c3 = p3_sess.post(
        f"{base_url}/api/sessions/register",
        json={"session_id": ws102_id},
        headers={"X-CSRFToken": p3_csrf},
        timeout=5,
    ).json()["pass"]["raw_code"]

    barrier = threading.Barrier(2)
    results = []
    lock = threading.Lock()

    def race(http_sess, csrf, code):
        barrier.wait(timeout=5)
        resp = http_sess.post(
            f"{base_url}/api/checkins",
            json={"session_id": ws102_id, "code": code},
            headers={"X-CSRFToken": csrf},
            timeout=10,
        )
        with lock:
            results.append((resp.status_code, resp.json()))

    t1 = threading.Thread(target=race, args=(v1_sess, v1_csrf, c2))
    t2 = threading.Thread(target=race, args=(v2_sess, v2_csrf, c3))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert len(results) == 2
    outcomes = sorted(r[1]["status_code"] for r in results)
    assert outcomes == ["BOARDED", "DENIED_FULL"]

    with app.app_context():
        cap = Capacity.query.filter_by(session_id=ws102_id).first()
        assert cap.checked_in_count == 2
        assert Checkin.query.filter_by(session_id=ws102_id).count() == 2


def test_server_filters_audit_and_all_screens_render(app):
    """T-13: All role screens render cleanly and server-side search/filters work."""
    p_client = app.test_client()
    login_as(p_client, "STU-2026-041", "PartPass123!")
    assert p_client.get("/participant/pass").status_code == 200

    v_client = app.test_client()
    login_as(v_client, "VOL-GATE-01", "VolPass123!")
    assert v_client.get("/kiosk").status_code == 200

    o_client = app.test_client()
    login_as(o_client, "ORG-LEAD-01", "OrgPass123!")
    assert o_client.get("/organizer/dashboard").status_code == 200
    assert o_client.get("/organizer/dashboard?q=Kabir").status_code == 200
    assert o_client.get("/organizer/sessions").status_code == 200
    assert o_client.get("/organizer/audit?result=ACCEPTED").status_code == 200

    # Filter summary for nonexistent query returns 0 recent check-ins
    empty_sum = o_client.get("/api/sessions/summary?q=NO_SUCH_STUDENT").get_json()
    assert empty_sum["recent_checkins"] == []


def test_vercel_postgres_url_normalization_and_prod_flags(app, client):
    """T-14: Postgres URLs normalize to psycopg, static serves from public/, demo logins hidden in prod."""
    from eventsync.config import build_engine_options, normalize_database_url

    assert normalize_database_url("postgres://u:p@host:5432/db") == "postgresql+psycopg://u:p@host:5432/db"
    assert normalize_database_url("postgresql://u:p@host:5432/db") == "postgresql+psycopg://u:p@host:5432/db"
    assert build_engine_options("postgresql+psycopg://u:p@host/db") == {"pool_pre_ping": True}

    # Static assets served from public/static at /static/*
    css_res = client.get("/static/css/eventsync.css")
    assert css_res.status_code == 200

    # Production config hides Demo logins drawer on /auth/login
    login_html = client.get("/auth/login").data.decode("utf-8")
    assert "Demo logins" not in login_html

    # Development flag enables Demo logins drawer
    app.config["SHOW_DEMO_LOGINS"] = True
    dev_html = client.get("/auth/login").data.decode("utf-8")
    assert "Demo logins" in dev_html

