from dataclasses import dataclass
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from accounts.models import UserProfile, get_user_role
from .models import Announcement, AuditLog, Event, Shift, Signup, Zone


@dataclass
class ServiceResult:
    ok: bool
    message: str
    status_code: int = 200
    signup: Signup | None = None
    shift: Shift | None = None
    audit_log: AuditLog | None = None


def _actor_label(user) -> str:
    return user.first_name or user.username


def find_conflicting_signup(user, shift: Shift) -> Signup | None:
    if not user or not user.is_authenticated:
        return None
    return (
        Signup.objects.filter(
            volunteer=user,
            status=Signup.Status.CONFIRMED,
            shift__start_at__lt=shift.end_at,
            shift__end_at__gt=shift.start_at,
        )
        .exclude(shift=shift)
        .select_related("shift", "shift__zone")
        .first()
    )


@transaction.atomic
def claim_seat(user, shift_id: int) -> ServiceResult:
    if get_user_role(user) != UserProfile.Role.VOLUNTEER:
        return ServiceResult(ok=False, message="Only volunteers can claim shift seats.", status_code=403)

    try:
        shift = (
            Shift.objects.select_for_update()
            .select_related("event", "zone")
            .get(pk=shift_id)
        )
    except Shift.DoesNotExist:
        return ServiceResult(ok=False, message="Shift not found.", status_code=404)

    existing = Signup.objects.filter(shift=shift, volunteer=user).first()
    if existing and existing.status == Signup.Status.CONFIRMED:
        return ServiceResult(
            ok=True,
            message="You are already signed up for this shift.",
            status_code=200,
            signup=existing,
            shift=shift,
        )

    if shift.status != Shift.Status.PUBLISHED:
        reason = "Only published shifts accept signups."
        log = AuditLog.objects.create(
            actor=user,
            action=AuditLog.Action.SIGNUP,
            target_model="Shift",
            target_id=shift.pk,
            old_state={"status": shift.status},
            new_state={"volunteer": user.username},
            result=AuditLog.Result.REJECTED,
            reason=reason,
        )
        return ServiceResult(ok=False, message=reason, status_code=400, shift=shift, audit_log=log)

    if shift.start_at < timezone.now():
        reason = "Cannot sign up for a past shift."
        log = AuditLog.objects.create(
            actor=user,
            action=AuditLog.Action.SIGNUP,
            target_model="Shift",
            target_id=shift.pk,
            old_state={"start_at": shift.start_at.isoformat()},
            new_state={"volunteer": user.username},
            result=AuditLog.Result.REJECTED,
            reason=reason,
        )
        return ServiceResult(ok=False, message=reason, status_code=400, shift=shift, audit_log=log)

    confirmed_count = Signup.objects.filter(
        shift=shift, status=Signup.Status.CONFIRMED
    ).count()
    if confirmed_count >= shift.capacity:
        if existing and existing.status == Signup.Status.WAITLIST:
            return ServiceResult(
                ok=True,
                message="You are already on the waitlist for this shift.",
                status_code=200,
                signup=existing,
                shift=shift,
            )
        old_status = existing.status if existing else None
        if existing:
            existing.status = Signup.Status.WAITLIST
            existing.save(update_fields=["status", "updated_at"])
            signup = existing
        else:
            signup = Signup.objects.create(
                shift=shift,
                volunteer=user,
                status=Signup.Status.WAITLIST,
            )
        log = AuditLog.objects.create(
            actor=user,
            action=AuditLog.Action.SIGNUP,
            target_model="Shift",
            target_id=shift.pk,
            old_state={"status": old_status},
            new_state={"status": Signup.Status.WAITLIST},
            result=AuditLog.Result.ACCEPTED,
            reason=f"{_actor_label(user)} joined waitlist for {shift.title}",
        )
        return ServiceResult(
            ok=True,
            message=f"Shift is full. You have been added to the waitlist for {shift.title}.",
            status_code=200,
            signup=signup,
            shift=shift,
            audit_log=log,
        )

    conflict = find_conflicting_signup(user, shift)
    if conflict is not None:
        reason = (
            f"Overlaps your {conflict.shift.start_at:%H:%M}–{conflict.shift.end_at:%H:%M} "
            f"at {conflict.shift.zone.name}."
        )
        log = AuditLog.objects.create(
            actor=user,
            action=AuditLog.Action.SIGNUP,
            target_model="Shift",
            target_id=shift.pk,
            old_state={"conflicting_shift_id": conflict.shift_id},
            new_state={"volunteer": user.username},
            result=AuditLog.Result.REJECTED,
            reason=reason,
        )
        return ServiceResult(ok=False, message=reason, status_code=400, shift=shift, audit_log=log)

    old_status = existing.status if existing else None
    try:
        if existing:
            existing.status = Signup.Status.CONFIRMED
            existing.save(update_fields=["status", "updated_at"])
            signup = existing
        else:
            signup = Signup.objects.create(
                shift=shift,
                volunteer=user,
                status=Signup.Status.CONFIRMED,
            )
    except IntegrityError:
        existing = Signup.objects.get(shift=shift, volunteer=user)
        return ServiceResult(
            ok=True,
            message="You are already signed up for this shift.",
            status_code=200,
            signup=existing,
            shift=shift,
        )

    log = AuditLog.objects.create(
        actor=user,
        action=AuditLog.Action.SIGNUP,
        target_model="Shift",
        target_id=shift.pk,
        old_state={"status": old_status, "confirmed": confirmed_count},
        new_state={"status": Signup.Status.CONFIRMED, "confirmed": confirmed_count + 1},
        result=AuditLog.Result.ACCEPTED,
        reason=f"{_actor_label(user)} joined {shift.title}",
    )
    return ServiceResult(
        ok=True,
        message=f"Seat confirmed for {shift.title}.",
        status_code=200,
        signup=signup,
        shift=shift,
        audit_log=log,
    )


@transaction.atomic
def withdraw(user, signup_id: int) -> ServiceResult:
    if get_user_role(user) != UserProfile.Role.VOLUNTEER:
        return ServiceResult(ok=False, message="Only volunteers can withdraw from shifts.", status_code=403)

    try:
        signup = (
            Signup.objects.select_for_update()
            .select_related("shift", "shift__zone")
            .get(pk=signup_id, volunteer=user)
        )
    except Signup.DoesNotExist:
        return ServiceResult(ok=False, message="Signup not found.", status_code=404)

    if signup.status == Signup.Status.WITHDRAWN:
        return ServiceResult(
            ok=True,
            message=f"Already withdrawn from {signup.shift.title}.",
            status_code=200,
            signup=signup,
            shift=signup.shift,
        )

    old_status = signup.status
    signup.status = Signup.Status.WITHDRAWN
    signup.save(update_fields=["status", "updated_at"])

    log = AuditLog.objects.create(
        actor=user,
        action=AuditLog.Action.WITHDRAW,
        target_model="Shift",
        target_id=signup.shift_id,
        old_state={"status": old_status},
        new_state={"status": Signup.Status.WITHDRAWN},
        result=AuditLog.Result.ACCEPTED,
        reason=f"{_actor_label(user)} withdrew from {signup.shift.title}",
    )

    if old_status == Signup.Status.CONFIRMED:
        waitlist_signup = (
            Signup.objects.filter(shift=signup.shift, status=Signup.Status.WAITLIST)
            .order_by("created_at")
            .first()
        )
        if waitlist_signup:
            waitlist_signup.status = Signup.Status.CONFIRMED
            waitlist_signup.save(update_fields=["status", "updated_at"])
            AuditLog.objects.create(
                actor=waitlist_signup.volunteer,
                action=AuditLog.Action.SIGNUP,
                target_model="Shift",
                target_id=signup.shift_id,
                old_state={"status": Signup.Status.WAITLIST},
                new_state={"status": Signup.Status.CONFIRMED},
                result=AuditLog.Result.ACCEPTED,
                reason="Auto-promoted from waitlist",
            )
    return ServiceResult(
        ok=True,
        message=f"You withdrew from {signup.shift.title}.",
        status_code=200,
        signup=signup,
        shift=signup.shift,
        audit_log=log,
    )


def _can_manage_shift(actor, event: Event) -> bool:
    role = get_user_role(actor)
    if role == UserProfile.Role.ADMIN:
        return True
    if role == UserProfile.Role.ORGANIZER and event.created_by_id == actor.id:
        return True
    return False


@transaction.atomic
def set_capacity(actor, shift_id: int, new_cap: int) -> ServiceResult:
    try:
        shift = (
            Shift.objects.select_for_update()
            .select_related("event", "zone")
            .get(pk=shift_id)
        )
    except Shift.DoesNotExist:
        return ServiceResult(ok=False, message="Shift not found.", status_code=404)

    if not _can_manage_shift(actor, shift.event):
        return ServiceResult(ok=False, message="Forbidden: you cannot edit this shift.", status_code=403)

    old_cap = shift.capacity
    if new_cap < 1:
        reason = "Capacity must be at least 1."
        log = AuditLog.objects.create(
            actor=actor,
            action=AuditLog.Action.CAPACITY_CHANGE,
            target_model="Shift",
            target_id=shift.pk,
            old_state={"capacity": old_cap},
            new_state={"capacity": new_cap},
            result=AuditLog.Result.REJECTED,
            reason=reason,
        )
        return ServiceResult(ok=False, message=reason, status_code=400, shift=shift, audit_log=log)

    enrolled = Signup.objects.filter(shift=shift, status=Signup.Status.CONFIRMED).count()
    if new_cap < enrolled:
        reason = f"Enrolled: {enrolled} — cannot reduce capacity below {enrolled}."
        log = AuditLog.objects.create(
            actor=actor,
            action=AuditLog.Action.CAPACITY_CHANGE,
            target_model="Shift",
            target_id=shift.pk,
            old_state={"capacity": old_cap, "enrolled": enrolled},
            new_state={"capacity": new_cap},
            result=AuditLog.Result.REJECTED,
            reason=reason,
        )
        return ServiceResult(ok=False, message=reason, status_code=400, shift=shift, audit_log=log)

    shift.capacity = new_cap
    shift.save(update_fields=["capacity", "updated_at"])
    log = AuditLog.objects.create(
        actor=actor,
        action=AuditLog.Action.CAPACITY_CHANGE,
        target_model="Shift",
        target_id=shift.pk,
        old_state={"capacity": old_cap},
        new_state={"capacity": new_cap},
        result=AuditLog.Result.ACCEPTED,
        reason=f"Capacity for {shift.title} set to {new_cap}",
    )
    return ServiceResult(
        ok=True,
        message=f"Capacity updated to {new_cap}.",
        status_code=200,
        shift=shift,
        audit_log=log,
    )


@transaction.atomic
def create_shift(
    actor,
    *,
    event: Event,
    zone: Zone,
    title: str,
    start_at,
    end_at,
    capacity: int,
    status: str = Shift.Status.DRAFT,
) -> ServiceResult:
    if not _can_manage_shift(actor, event):
        return ServiceResult(ok=False, message="Forbidden: you cannot create shifts for this event.", status_code=403)

    shift = Shift(
        event=event,
        zone=zone,
        title=title.strip(),
        start_at=start_at,
        end_at=end_at,
        capacity=capacity,
        status=status,
        created_by=actor,
    )
    try:
        shift.full_clean()
    except ValidationError as exc:
        reason = "; ".join(sum(exc.message_dict.values(), []))
        log = AuditLog.objects.create(
            actor=actor,
            action=AuditLog.Action.SHIFT_CREATE,
            target_model="Shift",
            target_id=0,
            old_state={},
            new_state={"title": title, "capacity": capacity},
            result=AuditLog.Result.REJECTED,
            reason=reason,
        )
        return ServiceResult(ok=False, message=reason, status_code=400, audit_log=log)

    shift.save()
    log = AuditLog.objects.create(
        actor=actor,
        action=AuditLog.Action.SHIFT_CREATE,
        target_model="Shift",
        target_id=shift.pk,
        old_state={},
        new_state={"title": shift.title, "capacity": shift.capacity, "status": shift.status},
        result=AuditLog.Result.ACCEPTED,
        reason=f"Created {shift.title}",
    )
    return ServiceResult(ok=True, message=f"Created {shift.title}.", status_code=201, shift=shift, audit_log=log)


@transaction.atomic
def update_shift(actor, shift_id: int, **fields) -> ServiceResult:
    try:
        shift = (
            Shift.objects.select_for_update()
            .select_related("event", "zone")
            .get(pk=shift_id)
        )
    except Shift.DoesNotExist:
        return ServiceResult(ok=False, message="Shift not found.", status_code=404)

    if not _can_manage_shift(actor, shift.event):
        return ServiceResult(ok=False, message="Forbidden: you cannot edit this shift.", status_code=403)

    new_event = fields.get("event") or shift.event
    if not _can_manage_shift(actor, new_event):
        return ServiceResult(
            ok=False,
            message="Forbidden: you cannot move this shift to that event.",
            status_code=403,
        )

    old_state = {
        "title": shift.title,
        "event_id": shift.event_id,
        "zone_id": shift.zone_id,
        "capacity": shift.capacity,
        "status": shift.status,
        "start_at": shift.start_at.isoformat(),
        "end_at": shift.end_at.isoformat(),
    }

    if "capacity" in fields and fields["capacity"] is not None:
        new_cap = int(fields["capacity"])
        enrolled = Signup.objects.filter(shift=shift, status=Signup.Status.CONFIRMED).count()
        if new_cap < enrolled:
            reason = f"Enrolled: {enrolled} — cannot reduce capacity below {enrolled}."
            log = AuditLog.objects.create(
                actor=actor,
                action=AuditLog.Action.CAPACITY_CHANGE,
                target_model="Shift",
                target_id=shift.pk,
                old_state={"capacity": shift.capacity, "enrolled": enrolled},
                new_state={"capacity": new_cap},
                result=AuditLog.Result.REJECTED,
                reason=reason,
            )
            return ServiceResult(ok=False, message=reason, status_code=400, shift=shift, audit_log=log)

    for key in ("title", "event", "zone", "start_at", "end_at", "capacity", "status"):
        if key in fields and fields[key] is not None:
            setattr(shift, key, fields[key])

    try:
        shift.full_clean()
    except ValidationError as exc:
        reason = "; ".join(sum(exc.message_dict.values(), []))
        log = AuditLog.objects.create(
            actor=actor,
            action=AuditLog.Action.SHIFT_UPDATE,
            target_model="Shift",
            target_id=shift.pk,
            old_state=old_state,
            new_state={"title": shift.title, "capacity": shift.capacity},
            result=AuditLog.Result.REJECTED,
            reason=reason,
        )
        return ServiceResult(ok=False, message=reason, status_code=400, shift=shift, audit_log=log)

    shift.save()
    new_state = {
        "title": shift.title,
        "event_id": shift.event_id,
        "zone_id": shift.zone_id,
        "capacity": shift.capacity,
        "status": shift.status,
        "start_at": shift.start_at.isoformat(),
        "end_at": shift.end_at.isoformat(),
    }
    action = (
        AuditLog.Action.CAPACITY_CHANGE
        if old_state["capacity"] != new_state["capacity"]
        else AuditLog.Action.SHIFT_UPDATE
    )
    log = AuditLog.objects.create(
        actor=actor,
        action=action,
        target_model="Shift",
        target_id=shift.pk,
        old_state=old_state,
        new_state=new_state,
        result=AuditLog.Result.ACCEPTED,
        reason=f"Updated {shift.title}",
    )
    return ServiceResult(ok=True, message=f"Saved {shift.title}.", status_code=200, shift=shift, audit_log=log)


@transaction.atomic
def publish_shift(actor, shift_id: int) -> ServiceResult:
    return update_shift(actor, shift_id, status=Shift.Status.PUBLISHED)


@transaction.atomic
def create_announcement(actor, *, title: str, body: str, event=None, zone=None, shift=None) -> ServiceResult:
    if not actor or not actor.is_authenticated:
        return ServiceResult(ok=False, message="Forbidden: authentication required.", status_code=403)
    ann = Announcement.objects.create(
        title=title.strip(),
        body=body.strip(),
        event=event,
        zone=zone,
        shift=shift,
        created_by=actor,
    )
    return ServiceResult(ok=True, message=f"Posted announcement: {ann.title}", status_code=201)

