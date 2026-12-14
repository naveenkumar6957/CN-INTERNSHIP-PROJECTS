"""Idempotent synthetic seed data for EventSync - Live Workshop Check-In (FR-08)."""

from datetime import timedelta
import os

from flask import current_app

from .extensions import db
from .models import AuditEntry, Capacity, Checkin, Event, ParticipantCode, Registration, Session, User, utcnow
from .security import generate_pass_code, hash_pass_code, next_public_id


def _get_seed_passwords() -> tuple[str, str, str]:
    """Read seed passwords from environment variables (test defaults allowed only in TESTING)."""
    org_pw = os.environ.get("SEED_ORGANIZER_PASSWORD", "").strip()
    vol_pw = os.environ.get("SEED_VOLUNTEER_PASSWORD", "").strip()
    part_pw = os.environ.get("SEED_PARTICIPANT_PASSWORD", "").strip()

    if current_app.config.get("TESTING"):
        org_pw = org_pw or "OrgPass123!"
        vol_pw = vol_pw or "VolPass123!"
        part_pw = part_pw or "PartPass123!"

    if not org_pw or not vol_pw or not part_pw:
        raise RuntimeError(
            "SEED_ORGANIZER_PASSWORD, SEED_VOLUNTEER_PASSWORD, and "
            "SEED_PARTICIPANT_PASSWORD must be set in environment variables."
        )
    return org_pw, vol_pw, part_pw


def seed_demo_data() -> dict:
    """Create minimal synthetic users, event, sessions, registrations, and initial check-ins.

    Safe to call multiple times: skips existing records by unique keys.
    """
    now = utcnow()
    created_users = 0
    org_pw, vol_pw, part_pw = _get_seed_passwords()

    demo_accounts = [
        ("USR-00001", "organizer@eventsync.local", "ORG-LEAD-01", "Meera Nair", "organizer", org_pw),
        ("USR-00002", "volunteer1@eventsync.local", "VOL-GATE-01", "Aarav Mehta", "volunteer", vol_pw),
        ("USR-00003", "volunteer2@eventsync.local", "VOL-GATE-02", "Rohan Verma", "volunteer", vol_pw),
        ("USR-00004", "ananya@eventsync.local", "STU-2026-041", "Ananya Rao", "participant", part_pw),
        ("USR-00005", "kabir@eventsync.local", "STU-2026-042", "Kabir Sen", "participant", part_pw),
        ("USR-00006", "diya@eventsync.local", "STU-2026-043", "Diya Menon", "participant", part_pw),
        ("USR-00007", "vikram@eventsync.local", "STU-2026-044", "Vikram Joshi", "participant", part_pw),
        ("USR-00008", "sana@eventsync.local", "STU-2026-045", "Sana Khan", "participant", part_pw),
    ]

    users_by_code: dict[str, User] = {}
    for public_id, email, campus_code, display_name, role, raw_pw in demo_accounts:
        user = User.query.filter_by(campus_code=campus_code).first()
        if user is None:
            user = User(
                public_id=public_id,
                email=email,
                campus_code=campus_code,
                display_name=display_name,
                role=role,
                is_active=True,
                created_at=now,
            )
            user.set_password(raw_pw)
            db.session.add(user)
            created_users += 1
        users_by_code[campus_code] = user

    db.session.flush()
    organizer = users_by_code["ORG-LEAD-01"]
    vol1 = users_by_code["VOL-GATE-01"]

    event = Event.query.filter_by(code="WS-2026").first()
    if event is None:
        event = Event(
            code="WS-2026",
            title="Campus Engineering Workshop Series 2026",
            description="Hands-on student technical tracks with live boarding-gate attendance.",
            is_active=True,
            created_by_id=organizer.id,
            created_at=now,
        )
        db.session.add(event)
        db.session.flush()

    session_specs = [
        ("WS-101", "A1", "Flask APIs & Concurrency Lab", "OPEN", 12),
        ("WS-102", "B2", "Last-Seat Race & Edge Lab", "OPEN", 2),
        ("WS-103", "C1", "Distributed Systems Briefing", "CLOSED", 15),
    ]

    sessions_by_code: dict[str, Session] = {}
    for s_code, gate, title, status, max_seats in session_specs:
        sess = Session.query.filter_by(code=s_code).first()
        if sess is None:
            sess = Session(
                event_id=event.id,
                code=s_code,
                gate_label=gate,
                title=title,
                starts_at=now - timedelta(minutes=15),
                ends_at=now + timedelta(hours=2),
                status=status,
                created_at=now,
            )
            db.session.add(sess)
            db.session.flush()
            cap = Capacity(
                session_id=sess.id,
                max_seats=max_seats,
                checked_in_count=0,
                updated_at=now,
            )
            db.session.add(cap)
        sessions_by_code[s_code] = sess

    db.session.flush()

    # Pre-register Kabir and Diya in WS-101, with Kabir already boarded (Seat #1)
    ws101 = sessions_by_code["WS-101"]
    ws102 = sessions_by_code["WS-102"]

    for campus_code, sess in [
        ("STU-2026-042", ws101),
        ("STU-2026-043", ws101),
        ("STU-2026-041", ws102),
        ("STU-2026-044", ws102),
        ("STU-2026-045", ws102),
    ]:
        participant = users_by_code[campus_code]
        reg = Registration.query.filter_by(
            participant_id=participant.id, session_id=sess.id
        ).first()
        if reg is None:
            reg = Registration(
                public_id=next_public_id("REG", Registration),
                participant_id=participant.id,
                session_id=sess.id,
                status="REGISTERED",
                registered_at=now - timedelta(minutes=10),
            )
            db.session.add(reg)
            db.session.flush()

    kabir = users_by_code["STU-2026-042"]
    kabir_checkin = Checkin.query.filter_by(
        participant_id=kabir.id, session_id=ws101.id
    ).first()
    if kabir_checkin is None:
        seed_raw = generate_pass_code(6)
        code_row = ParticipantCode(
            public_id=next_public_id("PASS", ParticipantCode),
            participant_id=kabir.id,
            session_id=ws101.id,
            code_hash=hash_pass_code(seed_raw),
            issued_at=now - timedelta(minutes=5),
            expires_at=now - timedelta(minutes=4),
            revoked=False,
            used_at=now - timedelta(minutes=4, seconds=30),
        )
        db.session.add(code_row)
        db.session.flush()

        ws101.capacity.checked_in_count = 1
        kabir_checkin = Checkin(
            public_id=next_public_id("CHK", Checkin),
            session_id=ws101.id,
            participant_id=kabir.id,
            participant_code_id=code_row.id,
            checked_in_by_id=vol1.id,
            seat_number=1,
            checked_in_at=now - timedelta(minutes=4, seconds=30),
        )
        db.session.add(kabir_checkin)
        kabir_reg = Registration.query.filter_by(
            participant_id=kabir.id, session_id=ws101.id
        ).first()
        if kabir_reg:
            kabir_reg.status = "BOARDED"

        audit = AuditEntry(
            public_id=next_public_id("AUD", AuditEntry),
            actor_id=vol1.id,
            actor_label=f"{vol1.campus_code} ({vol1.display_name})",
            action="CHECKIN_ATTEMPT",
            target_type="checkin",
            target_id=kabir_checkin.public_id,
            old_state="PENDING (0/12)",
            new_state="BOARDED:SEAT_1 (1/12)",
            result="ACCEPTED",
            details="Seeded initial check-in for Kabir Sen at Gate A1",
            created_at=now - timedelta(minutes=4, seconds=30),
        )
        db.session.add(audit)

    if AuditEntry.query.filter_by(action="SEED_INIT").first() is None:
        db.session.add(
            AuditEntry(
                public_id=next_public_id("AUD", AuditEntry),
                actor_id=organizer.id,
                actor_label=f"{organizer.campus_code} ({organizer.display_name})",
                action="SEED_INIT",
                target_type="event",
                target_id=event.code,
                old_state="EMPTY",
                new_state="SEEDED_3_GATES",
                result="ACCEPTED",
                details="Initialized synthetic EventSync workshop sessions WS-101, WS-102, WS-103",
                created_at=now,
            )
        )

    db.session.commit()
    return {
        "created_users": created_users,
        "sessions": [s.code for s in Session.query.order_by(Session.code).all()],
    }
