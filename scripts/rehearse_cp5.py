"""CP-5 Live Rehearsal Script (Waitress + SQLite WAL).

Exercises and logs:
1. Three timestamped state changes across independent browser sessions.
2. Duplicate check-in from a second browser (idempotent ALREADY_CHECKED_IN).
3. Code expired 20 seconds ago (rejected DENIED_EXPIRED).
4. Simultaneous two-kiosk race & last-seat race with 0 double counts.
"""

from datetime import timedelta
from pathlib import Path
import re
import sys
import tempfile
import threading

import requests
from waitress import create_server

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eventsync import create_app
from eventsync.config import TestConfig
from eventsync.extensions import db
from eventsync.models import AuditEntry, Capacity, Checkin, ParticipantCode, Registration, Session, User, utcnow
from eventsync.security import hash_pass_code, next_public_id
from eventsync.seed import seed_demo_data


def extract_csrf(html_bytes: bytes) -> str:
    text = html_bytes.decode("utf-8", errors="ignore")
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', text)
    if m:
        return m.group(1)
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', text)
    if m:
        return m.group(1)
    raise RuntimeError("CSRF token not found")


def http_login(base_url: str, ident: str, pw: str) -> tuple[requests.Session, str]:
    s = requests.Session()
    r1 = s.get(f"{base_url}/auth/login", timeout=5)
    csrf = extract_csrf(r1.content)
    r2 = s.post(
        f"{base_url}/auth/login",
        data={"csrf_token": csrf, "identifier": ident, "password": pw},
        timeout=5,
    )
    r2.raise_for_status()
    return s, extract_csrf(r2.content)


def main() -> None:
    lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        lines.append(msg)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = Path(tmpdir) / "cp5_rehearsal.db"

        class RehearsalConfig(TestConfig):
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path.as_posix()}"

        app = create_app(RehearsalConfig)
        with app.app_context():
            db.create_all()
            seed_demo_data()

        server = create_server(app, host="127.0.0.1", port=0, threads=6)
        base_url = f"http://127.0.0.1:{server.effective_port}"
        t = threading.Thread(target=server.run, daemon=True)
        t.start()

        try:
            log("=== EventSync CP-5 Live Rehearsal Evidence ===")
            with app.app_context():
                ws101_id = Session.query.filter_by(code="WS-101").first().id
                ws102_id = Session.query.filter_by(code="WS-102").first().id

            # Browser 1: Organizer polling dashboard
            org_s, _ = http_login(base_url, "ORG-LEAD-01", "OrgPass123!")
            # Browser 2: Participant Ananya
            p_s, p_csrf = http_login(base_url, "STU-2026-041", "PartPass123!")
            # Browser 3 & 4: Two volunteer kiosks
            k1_s, k1_csrf = http_login(base_url, "VOL-GATE-01", "VolPass123!")
            k2_s, k2_csrf = http_login(base_url, "VOL-GATE-02", "VolPass123!")

            # Event 1: Participant registers and receives 60s Boarding Pass
            reg = p_s.post(
                f"{base_url}/api/sessions/register",
                json={"session_id": ws101_id},
                headers={"X-CSRFToken": p_csrf},
                timeout=5,
            ).json()
            raw_code = reg["pass"]["raw_code"]
            log(f"[1] {reg['pass']['issued_at']} | PASS_ISSUE | Ananya issued code for WS-101 (expires {reg['pass']['expires_at']})")

            # Event 2: Kiosk 1 checks Ananya in
            chk1 = k1_s.post(
                f"{base_url}/api/checkins",
                json={"session_id": ws101_id, "code": raw_code},
                headers={"X-CSRFToken": k1_csrf},
                timeout=5,
            )
            d1 = chk1.json()
            log(f"[2] {d1['server_utc']} | KIOSK_1 | status={d1['status_code']} seat=#{d1['seat_number']} count={d1['checked_in_count']}/{d1['max_seats']}")

            # Event 3: Duplicate check-in from second browser (Kiosk 2)
            chk2 = k2_s.post(
                f"{base_url}/api/checkins",
                json={"session_id": ws101_id, "code": raw_code},
                headers={"X-CSRFToken": k2_csrf},
                timeout=5,
            )
            d2 = chk2.json()
            log(f"[3] {d2['server_utc']} | KIOSK_2_DUPLICATE | status={d2['status_code']} count={d2['checked_in_count']}/{d2['max_seats']} msg={d2['message']}")

            # Hidden Challenge: Code expired 20 seconds ago
            with app.app_context():
                diya = User.query.filter_by(campus_code="STU-2026-043").first()
                now = utcnow()
                exp_raw = "EXP20B"
                db.session.add(
                    ParticipantCode(
                        public_id=next_public_id("PASS", ParticipantCode),
                        participant_id=diya.id,
                        session_id=ws101_id,
                        code_hash=hash_pass_code(exp_raw, app.config["CODE_PEPPER"]),
                        issued_at=now - timedelta(seconds=80),
                        expires_at=now - timedelta(seconds=20),
                        revoked=False,
                    )
                )
                db.session.commit()

            exp_res = k2_s.post(
                f"{base_url}/api/checkins",
                json={"session_id": ws101_id, "code": exp_raw},
                headers={"X-CSRFToken": k2_csrf},
                timeout=5,
            )
            d_exp = exp_res.json()
            log(f"[4] {d_exp['server_utc']} | EXPIRED_20S_TEST | http={exp_res.status_code} status={d_exp['status_code']} count={d_exp['checked_in_count']}/{d_exp['max_seats']}")

            # Last-seat simultaneous race on WS-102 (cap=2)
            p1_s, p1_csrf = http_login(base_url, "STU-2026-041", "PartPass123!")
            c1 = p1_s.post(f"{base_url}/api/sessions/register", json={"session_id": ws102_id}, headers={"X-CSRFToken": p1_csrf}, timeout=5).json()["pass"]["raw_code"]
            k1_s.post(f"{base_url}/api/checkins", json={"session_id": ws102_id, "code": c1}, headers={"X-CSRFToken": k1_csrf}, timeout=5)

            p2_s, p2_csrf = http_login(base_url, "STU-2026-044", "PartPass123!")
            c2 = p2_s.post(f"{base_url}/api/sessions/register", json={"session_id": ws102_id}, headers={"X-CSRFToken": p2_csrf}, timeout=5).json()["pass"]["raw_code"]
            p3_s, p3_csrf = http_login(base_url, "STU-2026-045", "PartPass123!")
            c3 = p3_s.post(f"{base_url}/api/sessions/register", json={"session_id": ws102_id}, headers={"X-CSRFToken": p3_csrf}, timeout=5).json()["pass"]["raw_code"]

            barrier = threading.Barrier(2)
            race_out = []

            def racer(s, csrf, code):
                barrier.wait(timeout=5)
                r = s.post(f"{base_url}/api/checkins", json={"session_id": ws102_id, "code": code}, headers={"X-CSRFToken": csrf}, timeout=10)
                race_out.append((r.status_code, r.json()["status_code"]))

            rt1 = threading.Thread(target=racer, args=(k1_s, k1_csrf, c2))
            rt2 = threading.Thread(target=racer, args=(k2_s, k2_csrf, c3))
            rt1.start(); rt2.start(); rt1.join(); rt2.join()
            log(f"[5] LAST_SEAT_RACE | outcomes={sorted(race_out)}")

            # Organizer live summary reconciliation
            summary = org_s.get(f"{base_url}/api/sessions/summary", timeout=5).json()
            for card in summary["sessions"]:
                log(
                    f"[RECONCILE] {card['code']} (Gate {card['gate_label']}): "
                    f"boarded={card['checked_in_count']}/{card['max_seats']} "
                    f"unique_checkins={card['unique_checkins_count']}"
                )
        finally:
            server.close()
            with app.app_context():
                db.session.remove()
                db.engine.dispose()

    out_path = ROOT / "docs" / "CP5_REHEARSAL_LOG.txt"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
