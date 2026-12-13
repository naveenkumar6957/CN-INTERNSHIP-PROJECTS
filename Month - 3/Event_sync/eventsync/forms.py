"""Flask-WTF forms with server-side input validation rules (FR-01, FR-02, Security)."""

from flask_wtf import FlaskForm
from wtforms import IntegerField, PasswordField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, Length, NumberRange, Regexp


class LoginForm(FlaskForm):
    """Sign-in form accepting campus handle or synthetic email."""

    identifier = StringField(
        "Campus Handle or Email",
        validators=[DataRequired(), Length(min=3, max=120)],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(min=6, max=128)],
    )
    submit = SubmitField("Enter Terminal")


class RegisterForm(FlaskForm):
    """Synthetic participant registration form (no sensitive personal fields)."""

    display_name = StringField(
        "Display Name",
        validators=[
            DataRequired(),
            Length(min=2, max=80),
            Regexp(
                r"^[A-Za-z0-9 ._-]+$",
                message="Use letters, numbers, spaces, dots, or hyphens only.",
            ),
        ],
    )
    campus_code = StringField(
        "Campus Handle / ID (e.g. STU-2026-099)",
        validators=[
            DataRequired(),
            Length(min=4, max=32),
            Regexp(
                r"^[A-Za-z0-9-]+$",
                message="Use alphanumeric characters and hyphens only.",
            ),
        ],
    )
    email = StringField(
        "Campus Email",
        validators=[
            DataRequired(),
            Length(min=5, max=120),
            Regexp(
                r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
                message="Enter a valid campus email address.",
            ),
        ],
    )
    password = PasswordField(
        "Password (min 8 chars)",
        validators=[DataRequired(), Length(min=8, max=128)],
    )
    submit = SubmitField("Create Participant Account")


class SessionCreateForm(FlaskForm):
    """Organizer form to create a new workshop session & seat capacity."""

    code = StringField(
        "Session Code (e.g. WS-104)",
        validators=[
            DataRequired(),
            Length(min=3, max=24),
            Regexp(r"^[A-Za-z0-9-]+$", message="Alphanumeric and hyphens only."),
        ],
    )
    gate_label = StringField(
        "Gate Label (e.g. A2)",
        validators=[
            DataRequired(),
            Length(min=1, max=16),
            Regexp(r"^[A-Za-z0-9-]+$", message="Alphanumeric and hyphens only."),
        ],
    )
    title = StringField(
        "Session Title",
        validators=[DataRequired(), Length(min=3, max=120)],
    )
    max_seats = IntegerField(
        "Seat Capacity",
        validators=[DataRequired(), NumberRange(min=1, max=500)],
    )
    status = SelectField(
        "Gate Status",
        choices=[("OPEN", "OPEN"), ("DRAFT", "DRAFT"), ("CLOSED", "CLOSED")],
        default="OPEN",
    )
    submit = SubmitField("Create Gate Session")


class SessionUpdateForm(FlaskForm):
    """Organizer form to update gate status or seat capacity."""

    max_seats = IntegerField(
        "Seat Capacity",
        validators=[DataRequired(), NumberRange(min=1, max=500)],
    )
    status = SelectField(
        "Gate Status",
        choices=[("OPEN", "OPEN"), ("DRAFT", "DRAFT"), ("CLOSED", "CLOSED")],
    )
    submit = SubmitField("Update Gate")


class KioskCheckinForm(FlaskForm):
    """Volunteer Kiosk check-in submission form."""

    session_id = SelectField("Active Gate", coerce=int, validators=[DataRequired()])
    code = StringField(
        "Boarding Pass Code",
        validators=[DataRequired(), Length(min=4, max=64)],
    )
    submit = SubmitField("Verify & Board")
