from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST
from accounts.decorators import role_required
from accounts.models import UserProfile, get_user_role
from shifts.forms import EventSetupForm
from shifts.models import Announcement, AuditLog, Event, Shift, Signup, Zone
from shifts.querysets import announcements_for_user, audit_logs_for_user, shifts_for_user, zones_for_user
from shifts.services import create_announcement, create_shift, set_capacity, update_shift


@role_required(UserProfile.Role.ORGANIZER, UserProfile.Role.ADMIN)
def organizer_dashboard_view(request):
    role = get_user_role(request.user)
    shifts_qs = shifts_for_user(request.user)
    if role == UserProfile.Role.ORGANIZER:
        events = Event.objects.filter(created_by=request.user)
        shifts_qs = shifts_qs.filter(event__created_by=request.user)
    else:
        events = Event.objects.all()

    shifts_list = list(shifts_qs.order_by("start_at"))
    open_shifts = sum(1 for s in shifts_list if s.status == Shift.Status.PUBLISHED)
    total_cap = sum(s.capacity for s in shifts_list if s.status == Shift.Status.PUBLISHED)
    total_filled = sum(s.confirmed_count for s in shifts_list if s.status == Shift.Status.PUBLISHED)
    fill_rate = round((total_filled / total_cap) * 100) if total_cap else 0
    conflicts_caught = AuditLog.objects.filter(
        action=AuditLog.Action.SIGNUP, result=AuditLog.Result.REJECTED
    ).count()
    ticker_logs = AuditLog.objects.select_related("actor").order_by("-created_at")[:5]
    zones = Zone.objects.filter(event__in=events).select_related("event")
    announcements = announcements_for_user(request.user)[:5]

    return render(
        request,
        "shifts/organizer_dashboard.html",
        {
            "shifts": shifts_list,
            "events": events,
            "zones": zones,
            "open_shifts": open_shifts,
            "fill_rate": fill_rate,
            "conflicts_caught": conflicts_caught,
            "ticker_logs": ticker_logs,
            "announcements": announcements,
            "announcements_for_user": Announcement.objects.all().order_by("-created_at")[:5],
            "last_update": timezone.now(),
        },
    )


@role_required(UserProfile.Role.ORGANIZER, UserProfile.Role.ADMIN)
def shift_editor_drawer_view(request, shift_id: int | None = None):
    role = get_user_role(request.user)
    events = Event.objects.all() if role == UserProfile.Role.ADMIN else Event.objects.filter(created_by=request.user)
    zones = Zone.objects.filter(event__in=events).select_related("event")
    shift = None
    enrolled = 0
    if shift_id:
        shift = get_object_or_404(shifts_for_user(request.user), pk=shift_id)
        if role == UserProfile.Role.ORGANIZER and shift.event.created_by_id != request.user.id:
            return render(request, "errors/403.html", status=403)
        enrolled = Signup.objects.filter(shift=shift, status=Signup.Status.CONFIRMED).count()

    return render(
        request,
        "partials/shift_editor_drawer.html",
        {
            "shift": shift,
            "events": events,
            "zones": zones,
            "enrolled": enrolled,
            "statuses": Shift.Status.choices,
            "form_values": {},
            "selected_status": shift.status if shift else Shift.Status.DRAFT,
            "capacity_value": shift.capacity if shift else 6,
            "event_value": shift.event_id if shift else events.first().pk if events else "",
            "zone_value": shift.zone_id if shift else "",
        },
    )


@role_required(UserProfile.Role.ORGANIZER, UserProfile.Role.ADMIN)
def event_create_view(request):
    if request.method == "POST":
        form = EventSetupForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                event = Event.objects.create(
                    title=form.cleaned_data["title"],
                    description=form.cleaned_data["description"],
                    start_date=form.cleaned_data["start_date"],
                    end_date=form.cleaned_data["end_date"],
                    location_text=form.cleaned_data["location_text"],
                    created_by=request.user,
                )
                Zone.objects.create(
                    event=event,
                    name=form.cleaned_data["zone_name"],
                    description=form.cleaned_data["zone_description"],
                    color_token=Zone.ColorToken.TEAL,
                )
            return redirect("shifts:organizer_dashboard")
    else:
        form = EventSetupForm()

    return render(request, "shifts/event_form.html", {"form": form})


def _render_shift_editor_error(request, *, events, shift, enrolled, message, status=400):
    try:
        capacity_value = int(request.POST.get("capacity", shift.capacity if shift else 6))
    except (TypeError, ValueError):
        capacity_value = shift.capacity if shift else 6
    context = {
        "shift": shift,
        "events": events,
        "zones": Zone.objects.filter(event__in=events).select_related("event"),
        "enrolled": enrolled,
        "statuses": Shift.Status.choices,
        "form_values": request.POST,
        "form_error": message,
        "event_value": request.POST.get(
            "event_id",
            shift.event_id if shift else events.first().pk if events else "",
        ),
        "zone_value": request.POST.get("zone_id", shift.zone_id if shift else ""),
        "selected_status": request.POST.get(
            "status", shift.status if shift else Shift.Status.DRAFT
        ),
        "capacity_value": capacity_value,
    }
    if request.htmx:
        return render(request, "partials/shift_editor_drawer.html", context)
    return render(request, "shifts/shift_editor_page.html", context, status=status)


@role_required(UserProfile.Role.ORGANIZER, UserProfile.Role.ADMIN)
@require_POST
def shift_save_view(request, shift_id: int | None = None):
    role = get_user_role(request.user)
    events = Event.objects.all() if role == UserProfile.Role.ADMIN else Event.objects.filter(created_by=request.user)
    shift = get_object_or_404(shifts_for_user(request.user), pk=shift_id) if shift_id else None
    enrolled = Signup.objects.filter(shift=shift, status=Signup.Status.CONFIRMED).count() if shift else 0

    title = request.POST.get("title", "").strip()
    event_id = request.POST.get("event_id")
    zone_id = request.POST.get("zone_id")
    try:
        capacity = int(request.POST.get("capacity", ""))
    except (TypeError, ValueError):
        capacity = None
    status_val = request.POST.get("status", shift.status if shift else Shift.Status.DRAFT)
    start_raw = request.POST.get("start_at", "")
    end_raw = request.POST.get("end_at", "")

    start_at = parse_datetime(start_raw)
    end_at = parse_datetime(end_raw)
    if not title:
        error = "Enter a title for this shift."
    elif capacity is None:
        error = "Enter a valid capacity."
    elif not start_at or not end_at:
        error = "Enter a valid start and end time."
    else:
        error = None
    if error:
        return _render_shift_editor_error(
            request, events=events, shift=shift, enrolled=enrolled, message=error
        )

    if start_at and timezone.is_naive(start_at):
        start_at = timezone.make_aware(start_at)
    if end_at and timezone.is_naive(end_at):
        end_at = timezone.make_aware(end_at)

    event = events.filter(pk=event_id).first() if event_id else None
    if event is None:
        return _render_shift_editor_error(
            request,
            events=events,
            shift=shift,
            enrolled=enrolled,
            message="Choose an event that you can manage.",
        )
    zone = Zone.objects.filter(pk=zone_id, event=event).first() if zone_id else None
    if zone is None:
        return _render_shift_editor_error(
            request,
            events=events,
            shift=shift,
            enrolled=enrolled,
            message="Choose a zone belonging to the selected event.",
        )

    if shift_id:
        result = update_shift(
            request.user,
            shift_id,
            event=event,
            title=title or None,
            zone=zone,
            start_at=start_at,
            end_at=end_at,
            capacity=capacity,
            status=status_val,
        )
    else:
        result = create_shift(
            request.user,
            event=event,
            zone=zone,
            title=title,
            start_at=start_at,
            end_at=end_at,
            capacity=capacity,
            status=status_val,
        )

    if not result.ok:
        return _render_shift_editor_error(
            request,
            events=events,
            shift=shift,
            enrolled=enrolled,
            message=result.message,
            status=result.status_code,
        )
    if request.htmx:
        response = HttpResponse(status=204)
        response["HX-Redirect"] = "/organizer/"
        return response
    return redirect("shifts:organizer_dashboard")


@role_required(UserProfile.Role.ORGANIZER, UserProfile.Role.ADMIN)
@require_POST
def shift_capacity_view(request, shift_id: int):
    try:
        new_cap = int(request.POST.get("capacity", 0))
    except ValueError:
        return HttpResponse("Invalid capacity", status=400)
    result = set_capacity(request.user, shift_id, new_cap)
    if request.htmx:
        resp = HttpResponse(result.message, status=200 if result.ok else result.status_code)
        resp["HX-Trigger"] = (
            f'{{"vcToast": {{"message": "{result.message}", "ok": {"true" if result.ok else "false"}}}}}'
        )
        return resp
    if not result.ok:
        return HttpResponse(result.message, status=result.status_code)
    return redirect("shifts:organizer_dashboard")


@role_required(UserProfile.Role.ORGANIZER, UserProfile.Role.ZONE_LEAD, UserProfile.Role.ADMIN)
def roster_view(request):
    role = get_user_role(request.user)
    zones = list(zones_for_user(request.user))
    zone_id = request.GET.get("zone")
    selected_zone = None

    if zone_id and zone_id.isdigit():
        selected_zone = get_object_or_404(Zone, pk=int(zone_id))
        if role == UserProfile.Role.ZONE_LEAD and selected_zone.lead_id != request.user.id:
            return render(request, "errors/403.html", status=403)
    elif zones:
        selected_zone = zones[0]

    shifts_qs = shifts_for_user(request.user)
    if selected_zone:
        shifts_qs = shifts_qs.filter(zone=selected_zone)

    signups = (
        Signup.objects.filter(shift__in=shifts_qs, status=Signup.Status.CONFIRMED)
        .select_related("volunteer", "volunteer__profile", "shift", "shift__zone")
        .order_by("shift__start_at", "volunteer__username")
    )

    return render(
        request,
        "shifts/roster.html",
        {
            "zones": zones,
            "selected_zone": selected_zone,
            "signups": signups,
        },
    )


@role_required(UserProfile.Role.ORGANIZER, UserProfile.Role.ZONE_LEAD, UserProfile.Role.ADMIN)
@require_POST
def post_announcement_view(request):
    title = request.POST.get("title", "").strip()
    body = request.POST.get("body", "").strip()
    event_id = request.POST.get("event_id")
    zone_id = request.POST.get("zone_id")
    event = Event.objects.filter(pk=event_id).first() if event_id else None
    zone = Zone.objects.filter(pk=zone_id).first() if zone_id else None
    result = create_announcement(request.user, title=title, body=body, event=event, zone=zone)
    if not result.ok:
        return HttpResponse(result.message, status=result.status_code)
    return redirect(request.META.get("HTTP_REFERER", "/organizer/"))


@role_required(UserProfile.Role.ADMIN, UserProfile.Role.ORGANIZER, UserProfile.Role.ZONE_LEAD)
def audit_explorer_view(request):
    import json

    logs = audit_logs_for_user(request.user)
    actor_q = request.GET.get("actor", "").strip()
    action = request.GET.get("action", "").strip()
    result = request.GET.get("result", "").strip()
    if actor_q:
        logs = logs.filter(actor__username__icontains=actor_q)
    if action:
        logs = logs.filter(action=action)
    if result:
        logs = logs.filter(result=result)

    log_rows = list(logs[:100])
    for row in log_rows:
        row.old_json = json.dumps(row.old_state or {}, indent=2)
        row.new_json = json.dumps(row.new_state or {}, indent=2)

    return render(
        request,
        "shifts/audit.html",
        {
            "logs": log_rows,
            "actions": AuditLog.Action.choices,
            "results": AuditLog.Result.choices,
            "actor_q": actor_q,
            "selected_action": action,
            "selected_result": result,
        },
    )


def partial_live_pill_view(request):
    return render(
        request,
        "partials/live_pill.html",
        {"seconds_ago": 0, "last_success_iso": timezone.now().isoformat()},
    )

