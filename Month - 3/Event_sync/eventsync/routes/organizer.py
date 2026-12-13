"""Organizer Flight Control blueprint: live dashboard, session CRUD, code revocation, audit."""

from datetime import timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_

from ..extensions import db
from ..forms import SessionCreateForm, SessionUpdateForm
from ..models import AuditEntry, Capacity, Event, ParticipantCode, Session, User, utcnow
from ..security import roles_required
from ..services import get_session_summaries, record_audit, revoke_participant_passes

organizer_bp = Blueprint("organizer", __name__, url_prefix="/organizer")


@organizer_bp.route("/dashboard", methods=["GET"])
@roles_required("organizer")
def dashboard():
    session_id_filter = request.args.get("session_id", type=int)
    status_filter = request.args.get("status", default="", type=str).strip().upper()
    search_query = request.args.get("q", default="", type=str).strip()

    summary = get_session_summaries(
        session_id_filter=session_id_filter,
        status_filter=status_filter or None,
        search_query=search_query or None,
    )
    all_sessions = Session.query.order_by(Session.gate_label.asc(), Session.code.asc()).all()
    active_codes = (
        ParticipantCode.query.filter_by(revoked=False, used_at=None)
        .filter(ParticipantCode.expires_at > utcnow())
        .order_by(ParticipantCode.expires_at.asc())
        .all()
    )

    return render_template(
        "organizer/dashboard.html",
        summary=summary,
        all_sessions=all_sessions,
        active_codes=active_codes,
        selected_session_id=session_id_filter,
        selected_status=status_filter,
        search_query=search_query,
    )


@organizer_bp.route("/sessions", methods=["GET", "POST"])
@roles_required("organizer")
def sessions():
    create_form = SessionCreateForm()
    event = Event.query.filter_by(is_active=True).first()

    if create_form.validate_on_submit():
        code_norm = create_form.code.data.strip().upper()
        gate_norm = create_form.gate_label.data.strip().upper()
        title_clean = create_form.title.data.strip()

        if Session.query.filter_by(code=code_norm).first() is not None:
            flash(f"Session code {code_norm} already exists.", "danger")
        elif event is None:
            flash("No active workshop event found.", "danger")
        else:
            now = utcnow()
            sess = Session(
                event_id=event.id,
                code=code_norm,
                gate_label=gate_norm,
                title=title_clean,
                starts_at=now,
                ends_at=now + timedelta(hours=3),
                status=create_form.status.data,
                created_at=now,
            )
            db.session.add(sess)
            db.session.flush()

            cap = Capacity(
                session_id=sess.id,
                max_seats=create_form.max_seats.data,
                checked_in_count=0,
                updated_at=now,
            )
            db.session.add(cap)
            record_audit(
                actor=current_user,
                action="SESSION_CREATE",
                target_type="session",
                target_id=sess.code,
                old_state="NONE",
                new_state=f"{sess.status}:GATE_{sess.gate_label}:CAP_{cap.max_seats}",
                result="ACCEPTED",
                details=f"Created session {sess.title}",
            )
            db.session.commit()
            flash(f"Created Gate {sess.gate_label} ({sess.code}) with {cap.max_seats} seats.", "success")
            return redirect(url_for("organizer.sessions"))

    all_sessions = Session.query.order_by(Session.gate_label.asc(), Session.code.asc()).all()
    update_forms = {}
    for s in all_sessions:
        f = SessionUpdateForm(prefix=f"s{s.id}")
        f.max_seats.data = s.capacity.max_seats if s.capacity else 1
        f.status.data = s.status
        update_forms[s.id] = f

    return render_template(
        "organizer/sessions.html",
        create_form=create_form,
        sessions=all_sessions,
        update_forms=update_forms,
        event=event,
    )


@organizer_bp.route("/sessions/<int:session_id>/update", methods=["POST"])
@roles_required("organizer")
def update_session(session_id: int):
    sess = db.session.get(Session, session_id)
    if sess is None:
        flash("Session not found.", "danger")
        return redirect(url_for("organizer.sessions"))

    form = SessionUpdateForm(prefix=f"s{sess.id}")
    if not form.validate_on_submit():
        flash("Invalid session update values.", "danger")
        return redirect(url_for("organizer.sessions"))

    cap = sess.capacity
    new_max = form.max_seats.data
    new_status = form.status.data

    if new_max < cap.checked_in_count:
        record_audit(
            actor=current_user,
            action="SESSION_UPDATE",
            target_type="session",
            target_id=sess.code,
            old_state=f"CAP_{cap.max_seats}",
            new_state=f"CAP_{new_max}",
            result="REJECTED_BELOW_BOARDED",
            details=f"Cannot reduce capacity below {cap.checked_in_count} already boarded",
        )
        db.session.commit()
        flash(
            f"Cannot set capacity to {new_max}; {cap.checked_in_count} participants are already boarded.",
            "danger",
        )
        return redirect(url_for("organizer.sessions"))

    old_state = f"{sess.status}:CAP_{cap.max_seats}"
    sess.status = new_status
    cap.max_seats = new_max
    cap.updated_at = utcnow()
    new_state = f"{sess.status}:CAP_{cap.max_seats}"

    record_audit(
        actor=current_user,
        action="SESSION_UPDATE",
        target_type="session",
        target_id=sess.code,
        old_state=old_state,
        new_state=new_state,
        result="ACCEPTED",
        details=f"Updated Gate {sess.gate_label} configuration",
    )
    db.session.commit()
    flash(f"Updated {sess.code} ({new_state}).", "success")
    return redirect(url_for("organizer.sessions"))


@organizer_bp.route("/codes/<int:code_id>/revoke", methods=["POST"])
@roles_required("organizer")
def revoke_code(code_id: int):
    code_row = db.session.get(ParticipantCode, code_id)
    if code_row is None:
        flash("Boarding pass record not found.", "danger")
        return redirect(url_for("organizer.dashboard"))

    count = revoke_participant_passes(
        current_user,
        code_row.participant_id,
        code_row.session_id,
        "Revoked by Event Organizer from Flight Control",
    )
    flash(f"Revoked {count} active pass(es).", "info")
    return redirect(url_for("organizer.dashboard"))


@organizer_bp.route("/audit", methods=["GET"])
@roles_required("organizer")
def audit():
    result_filter = request.args.get("result", default="", type=str).strip()
    action_filter = request.args.get("action", default="", type=str).strip()
    search_query = request.args.get("q", default="", type=str).strip()

    q = AuditEntry.query.order_by(AuditEntry.created_at.desc(), AuditEntry.id.desc())
    if result_filter:
        q = q.filter(AuditEntry.result == result_filter)
    if action_filter:
        q = q.filter(AuditEntry.action == action_filter)
    if search_query:
        pat = f"%{search_query}%"
        q = q.filter(
            or_(
                AuditEntry.actor_label.ilike(pat),
                AuditEntry.target_id.ilike(pat),
                AuditEntry.details.ilike(pat),
                AuditEntry.public_id.ilike(pat),
            )
        )

    entries = q.limit(150).all()
    distinct_results = [
        r[0] for r in db.session.query(AuditEntry.result).distinct().order_by(AuditEntry.result).all()
    ]
    distinct_actions = [
        a[0] for a in db.session.query(AuditEntry.action).distinct().order_by(AuditEntry.action).all()
    ]

    return render_template(
        "organizer/audit.html",
        entries=entries,
        distinct_results=distinct_results,
        distinct_actions=distinct_actions,
        selected_result=result_filter,
        selected_action=action_filter,
        search_query=search_query,
    )
