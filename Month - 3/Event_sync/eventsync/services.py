"""Domain services: registration, 60s token lifecycle, atomic check-ins, and live summaries."""

from dataclasses import dataclass
from datetime import timedelta

from flask import current_app
from sqlalchemy import func, or_, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .extensions import db
from .models import (
    AuditEntry,
    Capacity,
    Checkin,
    Event,
    ParticipantCode,
    Registration,
    Session,
    User,
    ensure_utc,
    utcnow,
)
from .security import (
    build_qr_svg,
    format_pass_code,
    generate_pass_code,
    hash_pass_code,
    next_public_id,
    normalize_pass_code,
)


@dataclass
class CheckinOutcome:
    """Structured result returned by perform_checkin."""

    ok: bool
    http_status: int
    status_code: str  # BOARDED | ALREADY_CHECKED_IN | DENIED_*
    message: str
    session_code: str = ""
    gate_label: str = ""
    participant_name: str = ""
    participant_campus_code: str = ""
    seat_number: int | None = None
    checked_in_at_iso: str | None = None
    checked_in_count: int | None = None
    max_seats: int | None = None


def record_audit(
    *,
    actor: User | None = None,
    actor_id: int | None = None,
    actor_label: str | None = None,
    action: str,
    target_type: str,
    target_id: str,
    old_state: str,
    new_state: str,
    result: str,
    details: str = "",
) -> AuditEntry:
    """Append an immutable AuditEntry to the current DB session."""
    resolved_actor_id = actor_id if actor_id is not None else (actor.id if actor is not None else None)
    label = actor_label
    if not label:
        label = (
            f"{actor.campus_code} ({actor.display_name})"
            if actor is not None
            else "system"
        )
    entry = AuditEntry(
        public_id=next_public_id("AUD", AuditEntry),
        actor_id=resolved_actor_id,
        actor_label=label[:120],
        action=action[:64],
        target_type=target_type[:40],
        target_id=str(target_id)[:64],
        old_state=old_state[:255],
        new_state=new_state[:255],
        result=result[:64],
        details=details[:500],
        created_at=utcnow(),
    )
    db.session.add(entry)
    return entry


def _issue_fresh_code_in_tx(participant: User, session: Session) -> tuple[ParticipantCode, str]:
    """Revoke any active unrevoked codes for (participant, session) and create a new 60s code."""
    now = utcnow()
    ttl = int(current_app.config.get("PASS_TTL_SECONDS", 60))

    active_codes = ParticipantCode.query.filter_by(
        participant_id=participant.id,
        session_id=session.id,
        revoked=False,
    ).all()
    for old_code in active_codes:
        old_code.revoked = True
        old_code.revoked_at = now

    # Ensure no hash collision
    raw_code = generate_pass_code(6)
    code_hash = hash_pass_code(raw_code)
    while ParticipantCode.query.filter_by(code_hash=code_hash).first() is not None:
        raw_code = generate_pass_code(6)
        code_hash = hash_pass_code(raw_code)

    code_row = ParticipantCode(
        public_id=next_public_id("PASS", ParticipantCode),
        participant_id=participant.id,
        session_id=session.id,
        code_hash=code_hash,
        issued_at=now,
        expires_at=now + timedelta(seconds=ttl),
        revoked=False,
    )
    db.session.add(code_row)
    return code_row, raw_code


def register_participant_for_session(
    participant: User, session_id: int
) -> tuple[bool, str, dict]:
    """Register a participant for an OPEN session and issue their initial 60s pass."""
    session = db.session.get(Session, session_id)
    if session is None or not session.event.is_active:
        record_audit(
            actor=participant,
            action="SESSION_REGISTER",
            target_type="session",
            target_id=str(session_id),
            old_state="NONE",
            new_state="REJECTED",
            result="REJECTED_INVALID_SESSION",
            details="Session does not exist or event inactive",
        )
        db.session.commit()
        return False, "Workshop session not found or inactive.", {}

    if session.status != "OPEN":
        record_audit(
            actor=participant,
            action="SESSION_REGISTER",
            target_type="session",
            target_id=session.code,
            old_state=f"status={session.status}",
            new_state="REJECTED",
            result="REJECTED_SESSION_CLOSED",
            details="Registration requires an OPEN gate",
        )
        db.session.commit()
        return False, f"Gate {session.gate_label} ({session.code}) is currently {session.status}.", {}

    existing_reg = Registration.query.filter_by(
        participant_id=participant.id,
        session_id=session.id,
    ).first()

    if existing_reg is None:
        existing_reg = Registration(
            public_id=next_public_id("REG", Registration),
            participant_id=participant.id,
            session_id=session.id,
            status="REGISTERED",
            registered_at=utcnow(),
        )
        db.session.add(existing_reg)
        db.session.flush()
        record_audit(
            actor=participant,
            action="SESSION_REGISTER",
            target_type="registration",
            target_id=existing_reg.public_id,
            old_state="UNREGISTERED",
            new_state=f"REGISTERED:{session.code}",
            result="ACCEPTED",
            details=f"Enrolled in {session.code} (Gate {session.gate_label})",
        )

    code_row, raw_code = _issue_fresh_code_in_tx(participant, session)
    db.session.flush()
    record_audit(
        actor=participant,
        action="PASS_ISSUE",
        target_type="participant_code",
        target_id=code_row.public_id,
        old_state="NONE",
        new_state=f"ACTIVE_60S:{session.code}",
        result="ACCEPTED",
        details=f"Expires at {ensure_utc(code_row.expires_at).isoformat()}",
    )
    db.session.commit()

    qr_payload = f"EVENTSYNC|{session.code}|{raw_code}"
    return (
        True,
        f"Registered for {session.code} (Gate {session.gate_label}). Pass active for 60s.",
        {
            "registration_id": existing_reg.public_id,
            "session_id": session.id,
            "session_code": session.code,
            "raw_code": raw_code,
            "formatted_code": format_pass_code(raw_code),
            "qr_svg": build_qr_svg(qr_payload),
            "issued_at": ensure_utc(code_row.issued_at).isoformat(),
            "expires_at": ensure_utc(code_row.expires_at).isoformat(),
        },
    )


def rotate_participant_pass(participant: User, session_id: int) -> tuple[bool, str, dict]:
    """Rotate (revoke old + issue fresh 60s) Boarding Pass for an enrolled participant."""
    session = db.session.get(Session, session_id)
    if session is None or not session.event.is_active or session.status != "OPEN":
        return False, "Session is not open for pass generation.", {}

    reg = Registration.query.filter_by(
        participant_id=participant.id, session_id=session.id
    ).first()
    if reg is None:
        return False, "Register for this workshop session before issuing a pass.", {}

    already_checked_in = Checkin.query.filter_by(
        participant_id=participant.id, session_id=session.id
    ).first()
    if already_checked_in is not None:
        return (
            False,
            f"Already boarded at seat #{already_checked_in.seat_number}. No new pass needed.",
            {},
        )

    code_row, raw_code = _issue_fresh_code_in_tx(participant, session)
    db.session.flush()
    record_audit(
        actor=participant,
        action="PASS_ROTATE",
        target_type="participant_code",
        target_id=code_row.public_id,
        old_state="PREVIOUS_REVOKED",
        new_state=f"ACTIVE_60S:{session.code}",
        result="ACCEPTED",
        details=f"Expires at {ensure_utc(code_row.expires_at).isoformat()}",
    )
    db.session.commit()

    qr_payload = f"EVENTSYNC|{session.code}|{raw_code}"
    return (
        True,
        "Fresh 60-second Boarding Pass issued. Previous codes revoked.",
        {
            "session_id": session.id,
            "session_code": session.code,
            "raw_code": raw_code,
            "formatted_code": format_pass_code(raw_code),
            "qr_svg": build_qr_svg(qr_payload),
            "issued_at": ensure_utc(code_row.issued_at).isoformat(),
            "expires_at": ensure_utc(code_row.expires_at).isoformat(),
        },
    )


def revoke_participant_passes(
    actor: User, participant_id: int, session_id: int, reason: str
) -> int:
    """Revoke all active unrevoked codes for a participant in a session."""
    now = utcnow()
    codes = ParticipantCode.query.filter_by(
        participant_id=participant_id, session_id=session_id, revoked=False
    ).all()
    if not codes:
        return 0

    for code_row in codes:
        code_row.revoked = True
        code_row.revoked_at = now
        record_audit(
            actor=actor,
            action="PASS_REVOKE",
            target_type="participant_code",
            target_id=code_row.public_id,
            old_state="ACTIVE",
            new_state="REVOKED",
            result="ACCEPTED",
            details=reason,
        )
    db.session.commit()
    return len(codes)


def perform_checkin(
    actor: User,
    session_id: int,
    raw_code: str,
    *,
    simulate_failure_before_commit: bool = False,
) -> CheckinOutcome:
    """Validate boarding code and atomically check in participant.

    Uses SQLite BEGIN IMMEDIATE + atomic Capacity guard + DB UNIQUE constraints
    so simultaneous kiosk submissions can never double-count or exceed max_seats.
    """
    normalized = normalize_pass_code(raw_code)
    actor_id = actor.id
    actor_label = f"{actor.campus_code} ({actor.display_name})"

    if not normalized:
        record_audit(
            actor=actor,
            actor_label=actor_label,
            action="CHECKIN_ATTEMPT",
            target_type="session",
            target_id=str(session_id),
            old_state="NONE",
            new_state="NONE",
            result="REJECTED_EMPTY_CODE",
            details="No boarding code provided",
        )
        db.session.commit()
        return CheckinOutcome(
            ok=False,
            http_status=400,
            status_code="DENIED_INVALID_CODE",
            message="Enter or scan a valid boarding pass code.",
        )

    # End any implicit read transaction opened by Flask-Login before BEGIN IMMEDIATE
    db.session.commit()

    try:
        if db.engine.dialect.name == "sqlite":
            db.session.execute(text("BEGIN IMMEDIATE"))
        elif db.engine.dialect.name == "postgresql":
            db.session.execute(
                db.select(Capacity)
                .where(Capacity.session_id == session_id)
                .with_for_update()
            ).scalar_one_or_none()

        now = utcnow()
        session = db.session.get(Session, session_id)
        if session is None or not session.event.is_active:
            record_audit(
                actor_id=actor_id,
                actor_label=actor_label,
                action="CHECKIN_ATTEMPT",
                target_type="session",
                target_id=str(session_id),
                old_state="UNKNOWN_SESSION",
                new_state="UNCHANGED",
                result="REJECTED_INVALID_SESSION",
                details="Session not found or event inactive",
            )
            db.session.commit()
            return CheckinOutcome(
                ok=False,
                http_status=404,
                status_code="DENIED_INVALID_SESSION",
                message="Invalid workshop gate/session.",
            )

        if session.status != "OPEN":
            cap = session.capacity
            record_audit(
                actor_id=actor_id,
                actor_label=actor_label,
                action="CHECKIN_ATTEMPT",
                target_type="session",
                target_id=session.code,
                old_state=f"status={session.status}",
                new_state=f"status={session.status}",
                result="REJECTED_SESSION_CLOSED",
                details=f"Check-in rejected because gate is {session.status}",
            )
            db.session.commit()
            return CheckinOutcome(
                ok=False,
                http_status=400,
                status_code="DENIED_SESSION_CLOSED",
                message=f"Gate {session.gate_label} ({session.code}) is {session.status}.",
                session_code=session.code,
                gate_label=session.gate_label,
                checked_in_count=cap.checked_in_count if cap else 0,
                max_seats=cap.max_seats if cap else 0,
            )

        submitted_hash = hash_pass_code(normalized)
        code_row = ParticipantCode.query.filter_by(code_hash=submitted_hash).first()

        if code_row is None or code_row.session_id != session.id:
            cap = session.capacity
            detail = (
                "Code belongs to a different workshop session"
                if code_row is not None
                else "Unrecognized boarding code"
            )
            record_audit(
                actor_id=actor_id,
                actor_label=actor_label,
                action="CHECKIN_ATTEMPT",
                target_type="session",
                target_id=session.code,
                old_state="UNVERIFIED",
                new_state="UNCHANGED",
                result="REJECTED_INVALID_CODE",
                details=detail,
            )
            db.session.commit()
            return CheckinOutcome(
                ok=False,
                http_status=404,
                status_code="DENIED_INVALID_CODE",
                message=f"Boarding pass not valid for Gate {session.gate_label} ({session.code}).",
                session_code=session.code,
                gate_label=session.gate_label,
                checked_in_count=cap.checked_in_count if cap else 0,
                max_seats=cap.max_seats if cap else 0,
            )

        participant = db.session.get(User, code_row.participant_id)
        cap = session.capacity

        # Check idempotency FIRST if this participant already checked in for this session?
        # Wait: if code is explicitly revoked or expired, should expired/revoked be checked
        # before duplicate or duplicate before?
        # Let's check:
        # 1) If revoked -> REJECTED_REVOKED (unless already checked in? No, revoked token should fail as revoked!).
        # 2) If expired -> REJECTED_EXPIRED! (Wait: what if two kiosks scan the SAME active valid code concurrently? Neither is revoked/expired, so the second kiosk hits existing_checkin and gets ALREADY_CHECKED_IN!)
        # What if a volunteer double-scans the SAME active code 2 seconds later? Still not expired, hits existing_checkin -> ALREADY_CHECKED_IN!
        # What if a student rotates their code AFTER already checking in? Rotate blocks that, or if they scan a second valid code, it hits existing_checkin -> ALREADY_CHECKED_IN!
        if code_row.revoked:
            record_audit(
                actor_id=actor_id,
                actor_label=actor_label,
                action="CHECKIN_ATTEMPT",
                target_type="participant_code",
                target_id=code_row.public_id,
                old_state="REVOKED",
                new_state="UNCHANGED",
                result="REJECTED_REVOKED",
                details=f"Attempted revoked code for {participant.campus_code}",
            )
            db.session.commit()
            return CheckinOutcome(
                ok=False,
                http_status=409,
                status_code="DENIED_REVOKED",
                message="Boarding pass was revoked. Ask participant to generate a fresh pass.",
                session_code=session.code,
                gate_label=session.gate_label,
                participant_name=participant.display_name,
                participant_campus_code=participant.campus_code,
                checked_in_count=cap.checked_in_count,
                max_seats=cap.max_seats,
            )

        expires_at = ensure_utc(code_row.expires_at)
        if expires_at <= now:
            seconds_past = int((now - expires_at).total_seconds())
            record_audit(
                actor_id=actor_id,
                actor_label=actor_label,
                action="CHECKIN_ATTEMPT",
                target_type="participant_code",
                target_id=code_row.public_id,
                old_state="ACTIVE",
                new_state=f"EXPIRED_{seconds_past}S_AGO",
                result="REJECTED_EXPIRED",
                details=f"Token expired {seconds_past}s ago (server UTC)",
            )
            db.session.commit()
            return CheckinOutcome(
                ok=False,
                http_status=410,
                status_code="DENIED_EXPIRED",
                message=f"Boarding pass expired {max(1, seconds_past)}s ago. Refresh pass for a new 60s code.",
                session_code=session.code,
                gate_label=session.gate_label,
                participant_name=participant.display_name,
                participant_campus_code=participant.campus_code,
                checked_in_count=cap.checked_in_count,
                max_seats=cap.max_seats,
            )

        # Verify registration
        reg = Registration.query.filter_by(
            participant_id=participant.id, session_id=session.id
        ).first()
        if reg is None:
            record_audit(
                actor_id=actor_id,
                actor_label=actor_label,
                action="CHECKIN_ATTEMPT",
                target_type="participant_code",
                target_id=code_row.public_id,
                old_state="UNREGISTERED",
                new_state="UNCHANGED",
                result="REJECTED_UNREGISTERED",
                details="Participant not registered for session",
            )
            db.session.commit()
            return CheckinOutcome(
                ok=False,
                http_status=400,
                status_code="DENIED_UNREGISTERED",
                message="Participant is not registered for this session.",
                session_code=session.code,
                gate_label=session.gate_label,
            )

        # Idempotent duplicate check-in guard
        existing_checkin = Checkin.query.filter_by(
            participant_id=participant.id, session_id=session.id
        ).first()
        if existing_checkin is not None:
            checked_iso = ensure_utc(existing_checkin.checked_in_at).isoformat()
            record_audit(
                actor_id=actor_id,
                actor_label=actor_label,
                action="CHECKIN_ATTEMPT",
                target_type="checkin",
                target_id=existing_checkin.public_id,
                old_state=f"BOARDED:SEAT_{existing_checkin.seat_number}",
                new_state=f"BOARDED:SEAT_{existing_checkin.seat_number}",
                result="REJECTED_DUPLICATE",
                details=f"Idempotent repeat scan for {participant.campus_code}; count unchanged ({cap.checked_in_count}/{cap.max_seats})",
            )
            db.session.commit()
            return CheckinOutcome(
                ok=True,
                http_status=200,
                status_code="ALREADY_CHECKED_IN",
                message=f"Already checked in (Seat #{existing_checkin.seat_number}). No duplicate count added.",
                session_code=session.code,
                gate_label=session.gate_label,
                participant_name=participant.display_name,
                participant_campus_code=participant.campus_code,
                seat_number=existing_checkin.seat_number,
                checked_in_at_iso=checked_iso,
                checked_in_count=cap.checked_in_count,
                max_seats=cap.max_seats,
            )

        # Atomic capacity claim (belt-and-suspenders alongside BEGIN IMMEDIATE + CHECK constraint)
        updated_rows = db.session.execute(
            db.update(Capacity)
            .where(
                Capacity.session_id == session.id,
                Capacity.checked_in_count < Capacity.max_seats,
            )
            .values(
                checked_in_count=Capacity.checked_in_count + 1,
                updated_at=now,
            )
        ).rowcount

        if updated_rows == 0:
            db.session.refresh(cap)
            record_audit(
                actor_id=actor_id,
                actor_label=actor_label,
                action="CHECKIN_ATTEMPT",
                target_type="session",
                target_id=session.code,
                old_state=f"FULL:{cap.checked_in_count}/{cap.max_seats}",
                new_state=f"FULL:{cap.checked_in_count}/{cap.max_seats}",
                result="REJECTED_FULL",
                details=f"Session at maximum capacity ({cap.max_seats}); rejected {participant.campus_code}",
            )
            db.session.commit()
            return CheckinOutcome(
                ok=False,
                http_status=409,
                status_code="DENIED_FULL",
                message=f"Gate {session.gate_label} is FULL ({cap.checked_in_count}/{cap.max_seats} seats taken).",
                session_code=session.code,
                gate_label=session.gate_label,
                participant_name=participant.display_name,
                participant_campus_code=participant.campus_code,
                checked_in_count=cap.checked_in_count,
                max_seats=cap.max_seats,
            )

        db.session.expire(cap)
        db.session.refresh(cap)
        assigned_seat = cap.checked_in_count

        checkin = Checkin(
            public_id=next_public_id("CHK", Checkin),
            session_id=session.id,
            participant_id=participant.id,
            participant_code_id=code_row.id,
            checked_in_by_id=actor_id,
            seat_number=assigned_seat,
            checked_in_at=now,
        )
        code_row.used_at = now
        reg.status = "BOARDED"
        db.session.add(checkin)
        db.session.flush()

        record_audit(
            actor=None,
            actor_label=actor_label,
            action="CHECKIN_ATTEMPT",
            target_type="checkin",
            target_id=checkin.public_id,
            old_state=f"PENDING ({assigned_seat - 1}/{cap.max_seats})",
            new_state=f"BOARDED:SEAT_{assigned_seat} ({assigned_seat}/{cap.max_seats})",
            result="ACCEPTED",
            details=f"Boarded {participant.campus_code} at Gate {session.gate_label}",
        )

        if simulate_failure_before_commit:
            raise SQLAlchemyError("Simulated database failure before commit")

        db.session.commit()
        return CheckinOutcome(
            ok=True,
            http_status=201,
            status_code="BOARDED",
            message=f"Cleared for boarding! Assigned Seat #{assigned_seat} of {cap.max_seats}.",
            session_code=session.code,
            gate_label=session.gate_label,
            participant_name=participant.display_name,
            participant_campus_code=participant.campus_code,
            seat_number=assigned_seat,
            checked_in_at_iso=ensure_utc(checkin.checked_in_at).isoformat(),
            checked_in_count=cap.checked_in_count,
            max_seats=cap.max_seats,
        )

    except (IntegrityError, SQLAlchemyError) as exc:
        db.session.rollback()
        current_app.logger.warning("Check-in transaction rolled back safely: %s", type(exc).__name__)
        return CheckinOutcome(
            ok=False,
            http_status=500,
            status_code="DENIED_TRANSACTION_ROLLED_BACK",
            message="Check-in could not be completed safely and was rolled back. Please retry.",
        )


def get_session_summaries(
    *,
    session_id_filter: int | None = None,
    status_filter: str | None = None,
    search_query: str | None = None,
) -> dict:
    """Build reconciled per-session live summary and server-filtered check-in list."""
    now = utcnow()
    sessions_q = Session.query.join(Event).order_by(Session.gate_label.asc(), Session.code.asc())

    if session_id_filter:
        sessions_q = sessions_q.filter(Session.id == session_id_filter)
    if status_filter and status_filter in {"DRAFT", "OPEN", "CLOSED"}:
        sessions_q = sessions_q.filter(Session.status == status_filter)

    sessions = sessions_q.all()
    session_cards = []
    total_capacity = 0
    total_boarded = 0

    for sess in sessions:
        cap = sess.capacity
        max_seats = cap.max_seats if cap else 0
        # Reconcile directly from unique Checkin rows as source-of-truth verification
        unique_checkins = (
            db.session.query(func.count(Checkin.id))
            .filter(Checkin.session_id == sess.id)
            .scalar()
            or 0
        )
        registered_count = (
            db.session.query(func.count(Registration.id))
            .filter(Registration.session_id == sess.id)
            .scalar()
            or 0
        )
        occupied_seats = [
            row[0]
            for row in db.session.query(Checkin.seat_number)
            .filter(Checkin.session_id == sess.id)
            .order_by(Checkin.seat_number.asc())
            .all()
        ]
        boarded_count = cap.checked_in_count if cap else unique_checkins
        total_capacity += max_seats
        total_boarded += boarded_count

        session_cards.append(
            {
                "id": sess.id,
                "code": sess.code,
                "gate_label": sess.gate_label,
                "title": sess.title,
                "event_title": sess.event.title,
                "status": sess.status,
                "max_seats": max_seats,
                "checked_in_count": boarded_count,
                "unique_checkins_count": unique_checkins,
                "remaining_seats": max(0, max_seats - boarded_count),
                "registered_count": registered_count,
                "occupied_seats": occupied_seats,
                "is_full": boarded_count >= max_seats and max_seats > 0,
            }
        )

    # Server-side filtered recent check-ins
    checkins_q = (
        Checkin.query.join(Session, Checkin.session_id == Session.id)
        .join(User, Checkin.participant_id == User.id)
        .order_by(Checkin.checked_in_at.desc())
    )
    if session_id_filter:
        checkins_q = checkins_q.filter(Checkin.session_id == session_id_filter)
    if status_filter and status_filter in {"DRAFT", "OPEN", "CLOSED"}:
        checkins_q = checkins_q.filter(Session.status == status_filter)
    if search_query:
        like_pat = f"%{search_query.strip()}%"
        checkins_q = checkins_q.filter(
            or_(
                User.display_name.ilike(like_pat),
                User.campus_code.ilike(like_pat),
                Session.code.ilike(like_pat),
                Checkin.public_id.ilike(like_pat),
            )
        )

    recent_rows = []
    for chk in checkins_q.limit(50).all():
        recent_rows.append(
            {
                "public_id": chk.public_id,
                "session_id": chk.session_id,
                "session_code": chk.session.code,
                "gate_label": chk.session.gate_label,
                "participant_name": chk.participant.display_name,
                "participant_campus_code": chk.participant.campus_code,
                "checked_in_by": chk.checked_in_by.campus_code,
                "seat_number": chk.seat_number,
                "checked_in_at": ensure_utc(chk.checked_in_at).isoformat(),
            }
        )

    return {
        "ok": True,
        "server_utc": now.isoformat(),
        "totals": {
            "sessions_count": len(session_cards),
            "total_boarded": total_boarded,
            "total_capacity": total_capacity,
            "total_remaining": max(0, total_capacity - total_boarded),
        },
        "sessions": session_cards,
        "recent_checkins": recent_rows,
    }
