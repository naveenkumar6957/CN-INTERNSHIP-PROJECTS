"""Normalized SQLAlchemy models for EventSync - Live Workshop Check-In."""

from datetime import datetime, timezone

from flask_login import UserMixin
from sqlalchemy import CheckConstraint, UniqueConstraint
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow() -> datetime:
    """Return current UTC datetime with tzinfo."""
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Normalize naive SQLite datetimes back to timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class User(UserMixin, db.Model):
    """Minimal synthetic user account supporting role-based terminal access."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('participant', 'volunteer', 'organizer')",
            name="ck_users_valid_role",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    campus_code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    display_name = db.Column(db.String(80), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="participant")
    password_hash = db.Column(db.String(256), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    def set_password(self, raw_password: str) -> None:
        """Hash and store password securely using Werkzeug."""
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        """Verify candidate password against stored hash."""
        return check_password_hash(self.password_hash, raw_password)

    @property
    def is_organizer(self) -> bool:
        return self.role == "organizer"

    @property
    def is_volunteer(self) -> bool:
        return self.role == "volunteer"

    @property
    def is_participant(self) -> bool:
        return self.role == "participant"


class Event(db.Model):
    """Top-level workshop event (metaphor: Flight Series)."""

    __tablename__ = "events"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(500), nullable=False, default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    created_by = db.relationship("User", foreign_keys=[created_by_id])
    sessions = db.relationship(
        "Session", back_populates="event", cascade="all, delete-orphan"
    )


class Session(db.Model):
    """Individual workshop session (metaphor: Boarding Gate)."""

    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT', 'OPEN', 'CLOSED')",
            name="ck_sessions_valid_status",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id"), nullable=False)
    code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    gate_label = db.Column(db.String(16), nullable=False)
    title = db.Column(db.String(120), nullable=False)
    starts_at = db.Column(db.DateTime(timezone=True), nullable=False)
    ends_at = db.Column(db.DateTime(timezone=True), nullable=False)
    status = db.Column(db.String(16), nullable=False, default="OPEN")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    event = db.relationship("Event", back_populates="sessions")
    capacity = db.relationship(
        "Capacity",
        back_populates="session",
        uselist=False,
        cascade="all, delete-orphan",
    )
    registrations = db.relationship(
        "Registration", back_populates="session", cascade="all, delete-orphan"
    )
    codes = db.relationship(
        "ParticipantCode", back_populates="session", cascade="all, delete-orphan"
    )
    checkins = db.relationship(
        "Checkin", back_populates="session", cascade="all, delete-orphan"
    )


class Capacity(db.Model):
    """Seat capacity and atomic checked-in counter for a session."""

    __tablename__ = "capacities"
    __table_args__ = (
        CheckConstraint("max_seats >= 1", name="ck_capacities_positive_max"),
        CheckConstraint(
            "checked_in_count >= 0 AND checked_in_count <= max_seats",
            name="ck_capacities_within_bounds",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(
        db.Integer, db.ForeignKey("sessions.id"), unique=True, nullable=False
    )
    max_seats = db.Column(db.Integer, nullable=False)
    checked_in_count = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    session = db.relationship("Session", back_populates="capacity")


class Registration(db.Model):
    """Participant enrollment in a specific workshop session."""

    __tablename__ = "registrations"
    __table_args__ = (
        UniqueConstraint(
            "participant_id",
            "session_id",
            name="uq_registration_participant_session",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, nullable=False, index=True)
    participant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id"), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="REGISTERED")
    registered_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    participant = db.relationship("User", foreign_keys=[participant_id])
    session = db.relationship("Session", back_populates="registrations")


class ParticipantCode(db.Model):
    """Short-lived, server-hashed, revocable 60-second check-in token."""

    __tablename__ = "participant_codes"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, nullable=False, index=True)
    participant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id"), nullable=False)
    code_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    issued_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    revoked = db.Column(db.Boolean, nullable=False, default=False)
    revoked_at = db.Column(db.DateTime(timezone=True), nullable=True)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True)

    participant = db.relationship("User", foreign_keys=[participant_id])
    session = db.relationship("Session", back_populates="codes")


class Checkin(db.Model):
    """Unique accepted check-in record binding participant, session, and seat."""

    __tablename__ = "checkins"
    __table_args__ = (
        UniqueConstraint(
            "participant_id",
            "session_id",
            name="uq_checkin_participant_session",
        ),
        UniqueConstraint(
            "session_id",
            "seat_number",
            name="uq_checkin_session_seat",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, nullable=False, index=True)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id"), nullable=False)
    participant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    participant_code_id = db.Column(
        db.Integer, db.ForeignKey("participant_codes.id"), nullable=False
    )
    checked_in_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    seat_number = db.Column(db.Integer, nullable=False)
    checked_in_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    session = db.relationship("Session", back_populates="checkins")
    participant = db.relationship("User", foreign_keys=[participant_id])
    participant_code = db.relationship("ParticipantCode", foreign_keys=[participant_code_id])
    checked_in_by = db.relationship("User", foreign_keys=[checked_in_by_id])


class AuditEntry(db.Model):
    """Immutable audit trail of accepted and rejected state changes."""

    __tablename__ = "audit_entries"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    actor_label = db.Column(db.String(120), nullable=False)
    action = db.Column(db.String(64), nullable=False, index=True)
    target_type = db.Column(db.String(40), nullable=False)
    target_id = db.Column(db.String(64), nullable=False)
    old_state = db.Column(db.String(255), nullable=False)
    new_state = db.Column(db.String(255), nullable=False)
    result = db.Column(db.String(64), nullable=False, index=True)
    details = db.Column(db.String(500), nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    actor = db.relationship("User", foreign_keys=[actor_id])
