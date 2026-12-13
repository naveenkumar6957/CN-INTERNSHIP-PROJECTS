"""Participant terminal blueprint: session enrollment and 60s Boarding Pass."""

from flask import Blueprint, flash, redirect, render_template, request, session as flask_session, url_for
from flask_login import current_user

from ..models import Checkin, Event, ParticipantCode, Registration, Session, ensure_utc, utcnow
from ..security import roles_required
from ..services import (
    register_participant_for_session,
    revoke_participant_passes,
    rotate_participant_pass,
)

participant_bp = Blueprint("participant", __name__, url_prefix="/participant")


def _store_pass_in_cookie(session_id: int, payload: dict) -> None:
    passes = dict(flask_session.get("active_passes", {}))
    passes[str(session_id)] = {
        "raw_code": payload["raw_code"],
        "formatted_code": payload["formatted_code"],
        "qr_svg": payload["qr_svg"],
    }
    flask_session["active_passes"] = passes


def _clear_pass_in_cookie(session_id: int) -> None:
    passes = dict(flask_session.get("active_passes", {}))
    passes.pop(str(session_id), None)
    flask_session["active_passes"] = passes


@participant_bp.route("/pass", methods=["GET"])
@roles_required("participant")
def pass_terminal():
    now = utcnow()
    sessions = (
        Session.query.join(Event)
        .filter(Event.is_active.is_(True))
        .order_by(Session.gate_label.asc(), Session.code.asc())
        .all()
    )

    registrations = {
        r.session_id: r
        for r in Registration.query.filter_by(participant_id=current_user.id).all()
    }
    checkins = {
        c.session_id: c
        for c in Checkin.query.filter_by(participant_id=current_user.id).all()
    }
    cookie_passes = flask_session.get("active_passes", {})

    gate_cards = []
    for sess in sessions:
        cap = sess.capacity
        reg = registrations.get(sess.id)
        chk = checkins.get(sess.id)

        latest_code = (
            ParticipantCode.query.filter_by(
                participant_id=current_user.id, session_id=sess.id
            )
            .order_by(ParticipantCode.issued_at.desc())
            .first()
        )

        active_pass = None
        seconds_left = 0
        pass_state = "NONE"

        if chk is not None:
            pass_state = "BOARDED"
        elif latest_code is not None:
            exp = ensure_utc(latest_code.expires_at)
            if latest_code.revoked:
                pass_state = "REVOKED"
            elif exp <= now:
                pass_state = "EXPIRED"
            else:
                pass_state = "ACTIVE"
                seconds_left = max(0, int((exp - now).total_seconds()))
                cached = cookie_passes.get(str(sess.id))
                if cached:
                    active_pass = {
                        "formatted_code": cached["formatted_code"],
                        "raw_code": cached["raw_code"],
                        "qr_svg": cached["qr_svg"],
                        "expires_at": exp.isoformat(),
                        "seconds_left": seconds_left,
                    }

        gate_cards.append(
            {
                "session": sess,
                "capacity": cap,
                "registered": reg is not None,
                "checkin": chk,
                "pass_state": pass_state,
                "active_pass": active_pass,
                "seconds_left": seconds_left,
            }
        )

    return render_template("participant/pass.html", gate_cards=gate_cards)


@participant_bp.route("/register-session", methods=["POST"])
@roles_required("participant")
def register_session():
    session_id = request.form.get("session_id", type=int)
    if not session_id:
        flash("Select a valid workshop session.", "danger")
        return redirect(url_for("participant.pass_terminal"))

    ok, msg, payload = register_participant_for_session(current_user, session_id)
    if ok and payload:
        _store_pass_in_cookie(session_id, payload)
        flash(msg, "success")
    else:
        flash(msg, "danger")
    return redirect(url_for("participant.pass_terminal"))


@participant_bp.route("/pass/rotate", methods=["POST"])
@roles_required("participant")
def rotate_pass():
    session_id = request.form.get("session_id", type=int)
    if not session_id:
        flash("Select a valid workshop session.", "danger")
        return redirect(url_for("participant.pass_terminal"))

    ok, msg, payload = rotate_participant_pass(current_user, session_id)
    if ok and payload:
        _store_pass_in_cookie(session_id, payload)
        flash(msg, "success")
    else:
        flash(msg, "warning")
    return redirect(url_for("participant.pass_terminal"))


@participant_bp.route("/pass/revoke", methods=["POST"])
@roles_required("participant")
def revoke_pass():
    session_id = request.form.get("session_id", type=int)
    if not session_id:
        flash("Select a valid workshop session.", "danger")
        return redirect(url_for("participant.pass_terminal"))

    count = revoke_participant_passes(
        current_user,
        current_user.id,
        session_id,
        "Revoked by participant from Boarding Pass terminal",
    )
    _clear_pass_in_cookie(session_id)
    if count > 0:
        flash("Active Boarding Pass revoked immediately.", "info")
    else:
        flash("No active pass needed revocation.", "info")
    return redirect(url_for("participant.pass_terminal"))
