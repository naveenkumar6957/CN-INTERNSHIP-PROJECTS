from django.db.models import Count, Q
from accounts.models import UserProfile, get_user_role
from .models import Announcement, AuditLog, Shift, Zone


def shifts_for_user(user):
    """Scope shifts based on user role per §6 & BR-07."""
    role = get_user_role(user)
    base = (
        Shift.objects.select_related("event", "zone", "zone__lead", "created_by")
        .annotate(
            confirmed_signups_count=Count(
                "signups",
                filter=Q(signups__status="confirmed"),
            )
        )
    )
    if role == UserProfile.Role.ADMIN:
        return base
    if role == UserProfile.Role.ORGANIZER:
        return base.filter(Q(status=Shift.Status.PUBLISHED) | Q(event__created_by=user))
    if role == UserProfile.Role.ZONE_LEAD:
        return base.filter(zone__lead=user)
    return base.filter(status=Shift.Status.PUBLISHED)


def zones_for_user(user):
    role = get_user_role(user)
    if role == UserProfile.Role.ZONE_LEAD:
        return Zone.objects.filter(lead=user).select_related("event", "lead")
    return Zone.objects.all().select_related("event", "lead")


def announcements_for_user(user):
    """BR-12: Scope announcements to event/zone/shift visibility."""
    role = get_user_role(user)
    qs = Announcement.objects.select_related("event", "zone", "shift", "created_by")
    if role == UserProfile.Role.ADMIN:
        return qs
    global_broadcast = Q(event__isnull=True, zone__isnull=True, shift__isnull=True)
    if role == UserProfile.Role.ZONE_LEAD:
        led_zone_ids = Zone.objects.filter(lead=user).values_list("id", flat=True)
        led_event_ids = Zone.objects.filter(lead=user).values_list("event_id", flat=True)
        return qs.filter(
            global_broadcast
            | Q(zone_id__in=led_zone_ids)
            | Q(shift__zone_id__in=led_zone_ids)
            | Q(event_id__in=led_event_ids, zone__isnull=True, shift__isnull=True)
        )
    if role == UserProfile.Role.ORGANIZER:
        return qs.filter(
            global_broadcast
            | Q(event__created_by=user)
            | Q(zone__event__created_by=user)
            | Q(shift__event__created_by=user)
            | Q(shift__status=Shift.Status.PUBLISHED)
        )
    return qs.filter(
        global_broadcast
        | Q(shift__status=Shift.Status.PUBLISHED)
        | Q(shift__isnull=True)
    )


def audit_logs_for_user(user):
    """Scope AuditLog visibility per §6."""
    role = get_user_role(user)
    qs = AuditLog.objects.select_related("actor")
    if role == UserProfile.Role.ADMIN:
        return qs
    if role == UserProfile.Role.ORGANIZER:
        own_shift_ids = Shift.objects.filter(event__created_by=user).values_list("id", flat=True)
        return qs.filter(
            Q(actor=user)
            | Q(target_model="Shift", target_id__in=own_shift_ids)
        )
    if role == UserProfile.Role.ZONE_LEAD:
        zone_shift_ids = Shift.objects.filter(zone__lead=user).values_list("id", flat=True)
        return qs.filter(
            Q(actor=user)
            | Q(target_model="Shift", target_id__in=zone_shift_ids)
        )
    return qs.filter(actor=user)

