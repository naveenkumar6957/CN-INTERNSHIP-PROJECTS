"""Authentication and role-based terminal routing blueprint."""

from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func

from ..extensions import db
from ..forms import LoginForm, RegisterForm
from ..models import User, utcnow
from ..security import next_public_id
from ..services import record_audit

auth_bp = Blueprint("auth", __name__)


def _redirect_for_role(user: User):
    if user.role == "organizer":
        return redirect(url_for("organizer.dashboard"))
    if user.role == "volunteer":
        return redirect(url_for("kiosk.index"))
    return redirect(url_for("participant.pass_terminal"))


@auth_bp.route("/")
def index():
    if current_user.is_authenticated:
        return _redirect_for_role(current_user)
    return redirect(url_for("auth.login"))


@auth_bp.route("/auth/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return _redirect_for_role(current_user)

    form = LoginForm()
    if form.validate_on_submit():
        ident = form.identifier.data.strip()
        user = User.query.filter(
            (func.lower(User.email) == ident.lower())
            | (func.upper(User.campus_code) == ident.upper())
        ).first()

        if user is None or not user.is_active or not user.check_password(form.password.data):
            record_audit(
                actor=None,
                actor_label=ident[:80],
                action="AUTH_LOGIN_FAILED",
                target_type="user",
                target_id=ident[:64],
                old_state="ANONYMOUS",
                new_state="REJECTED",
                result="REJECTED_CREDENTIALS",
                details="Invalid campus handle/email or password",
            )
            db.session.commit()
            flash("Invalid campus handle/email or password.", "danger")
            return render_template("auth/login.html", form=form), 401

        login_user(user)
        record_audit(
            actor=user,
            action="AUTH_LOGIN",
            target_type="user",
            target_id=user.public_id,
            old_state="ANONYMOUS",
            new_state=f"AUTHENTICATED:{user.role}",
            result="ACCEPTED",
            details=f"Signed in to {user.role} terminal",
        )
        db.session.commit()
        return _redirect_for_role(user)

    return render_template("auth/login.html", form=form)


@auth_bp.route("/auth/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return _redirect_for_role(current_user)

    form = RegisterForm()
    if form.validate_on_submit():
        email_norm = form.email.data.strip().lower()
        campus_norm = form.campus_code.data.strip().upper()
        display_name = form.display_name.data.strip()

        existing = User.query.filter(
            (func.lower(User.email) == email_norm)
            | (func.upper(User.campus_code) == campus_norm)
        ).first()
        if existing is not None:
            flash("That campus handle or email is already registered.", "danger")
            return render_template("auth/register.html", form=form), 409

        # Role is strictly forced to 'participant' on self-registration
        user = User(
            public_id=next_public_id("USR", User),
            email=email_norm,
            campus_code=campus_norm,
            display_name=display_name,
            role="participant",
            is_active=True,
            created_at=utcnow(),
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.flush()

        record_audit(
            actor=user,
            action="USER_REGISTER",
            target_type="user",
            target_id=user.public_id,
            old_state="NONE",
            new_state="REGISTERED:participant",
            result="ACCEPTED",
            details=f"Self-registered synthetic account {user.campus_code}",
        )
        db.session.commit()

        login_user(user)
        flash("Boarding profile created! Choose a workshop gate below.", "success")
        return redirect(url_for("participant.pass_terminal"))

    return render_template("auth/register.html", form=form)


@auth_bp.route("/auth/logout", methods=["POST"])
@login_required
def logout():
    record_audit(
        actor=current_user,
        action="AUTH_LOGOUT",
        target_type="user",
        target_id=current_user.public_id,
        old_state=f"AUTHENTICATED:{current_user.role}",
        new_state="ANONYMOUS",
        result="ACCEPTED",
        details="Signed out",
    )
    db.session.commit()
    logout_user()
    flash("Signed out of EventSync terminal.", "info")
    return redirect(url_for("auth.login"))
