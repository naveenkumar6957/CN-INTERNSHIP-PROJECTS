"""Volunteer checker kiosk blueprint."""

from flask import Blueprint, render_template, request
from flask_login import current_user

from ..forms import KioskCheckinForm
from ..models import Event, Session
from ..security import roles_required
from ..services import perform_checkin

kiosk_bp = Blueprint("kiosk", __name__)


@kiosk_bp.route("/kiosk", methods=["GET", "POST"])
@roles_required("volunteer", "organizer")
def index():
    sessions = (
        Session.query.join(Event)
        .filter(Event.is_active.is_(True))
        .order_by(Session.gate_label.asc(), Session.code.asc())
        .all()
    )
    form = KioskCheckinForm()
    form.session_id.choices = [
        (
            s.id,
            f"Gate {s.gate_label} // {s.code} - {s.title} [{s.status}] "
            f"({s.capacity.checked_in_count}/{s.capacity.max_seats})",
        )
        for s in sessions
    ]

    selected_session_id = request.args.get("session_id", type=int)
    if request.method == "GET" and selected_session_id:
        form.session_id.data = selected_session_id

    outcome = None
    if form.validate_on_submit():
        outcome = perform_checkin(
            current_user,
            form.session_id.data,
            form.code.data,
        )
        form.code.data = ""

    return render_template(
        "kiosk/index.html",
        form=form,
        sessions=sessions,
        outcome=outcome,
    )
