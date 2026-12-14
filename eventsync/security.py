"""Security helpers: RBAC decorators, token hashing, and inline SVG QR rendering."""

import hashlib
import hmac
import io
import re
import secrets
from functools import wraps

import qrcode
import qrcode.image.svg
from flask import abort, current_app, jsonify, request
from flask_login import current_user, login_required

from .extensions import db
from .models import AuditEntry, utcnow

# Unambiguous alphanumeric alphabet (excludes 0, O, 1, I)
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def normalize_pass_code(raw_code: str) -> str:
    """Normalize user/scanner code input (uppercase alphanumeric only).

    Supports either bare 6-8 char codes (e.g. 'K7M9-P2') or QR payloads
    formatted as 'EVENTSYNC|<session_code>|<pass_code>'.
    """
    if not raw_code:
        return ""
    cleaned = raw_code.strip()
    if "|" in cleaned:
        parts = [p.strip() for p in cleaned.split("|") if p.strip()]
        cleaned = parts[-1] if parts else ""
    return re.sub(r"[^A-Z0-9]", "", cleaned.upper())


def generate_pass_code(length: int = 6) -> str:
    """Generate a cryptographically random short-lived boarding pass code."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


def format_pass_code(code: str) -> str:
    """Format 6-char code cleanly as ABC-DEF for visual readability."""
    norm = normalize_pass_code(code)
    if len(norm) == 6:
        return f"{norm[:3]}-{norm[3:]}"
    return norm


def hash_pass_code(raw_code: str, pepper: str | None = None) -> str:
    """Return HMAC-SHA256 hex digest of a normalized boarding pass code."""
    secret = pepper if pepper is not None else current_app.config["CODE_PEPPER"]
    normalized = normalize_pass_code(raw_code)
    return hmac.new(
        secret.encode("utf-8"),
        normalized.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def build_qr_svg(payload: str) -> str:
    """Generate a crisp inline SVG QR code without writing temp image files."""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    svg_text = buf.getvalue().decode("utf-8")
    # Remove XML declaration so SVG embeds cleanly into HTML5 templates
    svg_text = re.sub(r"<\?xml[^>]*\?>\s*", "", svg_text)
    return svg_text


def next_public_id(prefix: str, model_cls) -> str:
    """Generate predictable human-readable IDs (FR-02), collision-safe on Postgres."""
    if db.engine.dialect.name == "postgresql":
        return f"{prefix}-{secrets.token_hex(4).upper()}"
    max_id = db.session.query(db.func.coalesce(db.func.max(model_cls.id), 0)).scalar()
    return f"{prefix}-{int(max_id) + 1:05d}"


def roles_required(*allowed_roles: str):
    """Enforce server-side role authorization and audit unauthorized attempts."""

    def decorator(view_fn):
        @wraps(view_fn)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in allowed_roles:
                entry = AuditEntry(
                    public_id=next_public_id("AUD", AuditEntry),
                    actor_id=current_user.id,
                    actor_label=f"{current_user.campus_code} ({current_user.display_name})",
                    action="AUTH_DENIED",
                    target_type="endpoint",
                    target_id=request.path[:64],
                    old_state=f"role={current_user.role}",
                    new_state="blocked",
                    result="REJECTED_UNAUTHORIZED",
                    details=f"Required role in {allowed_roles}",
                    created_at=utcnow(),
                )
                db.session.add(entry)
                db.session.commit()
                if request.path.startswith("/api/"):
                    return (
                        jsonify(
                            {
                                "ok": False,
                                "error": "Forbidden",
                                "message": "You do not have clearance for this gate action.",
                            }
                        ),
                        403,
                    )
                abort(403)
            return view_fn(*args, **kwargs)

        return wrapped

    return decorator
