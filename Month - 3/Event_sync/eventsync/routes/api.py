"""JSON API endpoints for registration, atomic check-in, and 2-second live polling."""

from flask import Blueprint, jsonify, request, session as flask_session
from flask_login import current_user

from ..models import Checkin, ParticipantCode, Session, ensure_utc, utcnow
from ..security import roles_required
from ..services import (
    get_session_summaries,
    perform_checkin,
    register_participant_for_session,
)

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.route("/health", methods=["GET"])
def health():
    return jsonify({"ok": True, "server_utc": utcnow().isoformat()})


@api_bp.route("/sessions/register", methods=["POST"])
@roles_required("participant")
def api_register_session():
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    if not isinstance(session_id, int):
        try:
            session_id = int(session_id)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "message": "Valid integer session_id required."}), 400

    ok, msg, payload = register_participant_for_session(current_user, session_id)
    if not ok:
        return jsonify({"ok": False, "message": msg}), 400

    passes = dict(flask_session.get("active_passes", {}))
    passes[str(session_id)] = {
        "raw_code": payload["raw_code"],
        "formatted_code": payload["formatted_code"],
        "qr_svg": payload["qr_svg"],
    }
    flask_session["active_passes"] = passes
    return jsonify({"ok": True, "message": msg, "pass": payload}), 201


@api_bp.route("/checkins", methods=["POST"])
@roles_required("volunteer", "organizer")
def api_checkin():
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    raw_code = str(data.get("code", ""))

    if not isinstance(session_id, int):
        try:
            session_id = int(session_id)
        except (TypeError, ValueError):
            return jsonify(
                {
                    "ok": False,
                    "status_code": "DENIED_INVALID_SESSION",
                    "message": "Valid session_id is required.",
                }
            ), 400

    outcome = perform_checkin(current_user, session_id, raw_code)
    return (
        jsonify(
            {
                "ok": outcome.ok,
                "status_code": outcome.status_code,
                "message": outcome.message,
                "session_code": outcome.session_code,
                "gate_label": outcome.gate_label,
                "participant_name": outcome.participant_name,
                "participant_campus_code": outcome.participant_campus_code,
                "seat_number": outcome.seat_number,
                "checked_in_at": outcome.checked_in_at_iso,
                "checked_in_count": outcome.checked_in_count,
                "max_seats": outcome.max_seats,
                "server_utc": utcnow().isoformat(),
            }
        ),
        outcome.http_status,
    )


@api_bp.route("/sessions/summary", methods=["GET"])
@roles_required("volunteer", "organizer")
def api_sessions_summary():
    session_id_filter = request.args.get("session_id", type=int)
    status_filter = request.args.get("status", default="", type=str).strip().upper()
    search_query = request.args.get("q", default="", type=str).strip()

    # Volunteers see aggregate counts and gate summaries; organizers get full filtered list
    summary = get_session_summaries(
        session_id_filter=session_id_filter,
        status_filter=status_filter or None,
        search_query=search_query or None if current_user.is_organizer else None,
    )
    if current_user.role == "volunteer":
        summary["recent_checkins"] = []
    return jsonify(summary)


@api_bp.route("/participant/status", methods=["GET"])
@roles_required("participant")
def api_participant_status():
    now = utcnow()
    checkins = {
        c.session_id: c
        for c in Checkin.query.filter_by(participant_id=current_user.id).all()
    }
    sessions = Session.query.order_by(Session.id.asc()).all()
    items = []
    for sess in sessions:
        chk = checkins.get(sess.id)
        latest_code = (
            ParticipantCode.query.filter_by(
                participant_id=current_user.id, session_id=sess.id
            )
            .order_by(ParticipantCode.issued_at.desc())
            .first()
        )
        state = "NONE"
        seconds_left = 0
        if chk is not None:
            state = "BOARDED"
        elif latest_code is not None:
            exp = ensure_utc(latest_code.expires_at)
            if latest_code.revoked:
                state = "REVOKED"
            elif exp <= now:
                state = "EXPIRED"
            else:
                state = "ACTIVE"
                seconds_left = max(0, int((exp - now).total_seconds()))

        items.append(
            {
                "session_id": sess.id,
                "session_code": sess.code,
                "status": sess.status,
                "checked_in_count": sess.capacity.checked_in_count if sess.capacity else 0,
                "max_seats": sess.capacity.max_seats if sess.capacity else 0,
                "pass_state": state,
                "seconds_left": seconds_left,
                "seat_number": chk.seat_number if chk else None,
            }
        )

    return jsonify({"ok": True, "server_utc": now.isoformat(), "sessions": items})
