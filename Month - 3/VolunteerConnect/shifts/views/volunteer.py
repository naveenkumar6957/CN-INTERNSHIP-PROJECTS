from datetime import timedelta
from django.contrib.auth.decorators import login_required
from django.db.models import F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from accounts.decorators import role_required
from accounts.models import UserProfile, get_user_role
from shifts.models import AuditLog, Shift, Signup, Zone
from shifts.querysets import announcements_for_user, shifts_for_user
from shifts.services import claim_seat, find_conflicting_signup, withdraw


def _user_confirmed_shift_ids(user):
    return set(
        Signup.objects.filter(volunteer=user, status=Signup.Status.CONFIRMED).values_list(
            "shift_id", flat=True
        )
    )


@login_required
def discover_view(request):
    qs = shifts_for_user(request.user)
    q = request.GET.get("q", "").strip()
    zone_id = request.GET.get("zone", "").strip()
    date_from = request.GET.get("from", "").strip()
    date_to = request.GET.get("to", "").strip()
    only_avail = request.GET.get("available") == "1"

    if q:
        qs = qs.filter(
            Q(title__icontains=q) | Q(event__title__icontains=q) | Q(zone__name__icontains=q)
        )
    if zone_id.isdigit():
        qs = qs.filter(zone_id=int(zone_id))
    if date_from:
        qs = qs.filter(start_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(start_at__date__lte=date_to)
    if only_avail:
        qs = qs.filter(confirmed_signups_count__lt=F("capacity"))

    shifts_list = list(qs.order_by("start_at"))
    zones = Zone.objects.select_related("event").all()
    confirmed_ids = _user_confirmed_shift_ids(request.user)
    announcements = announcements_for_user(request.user)[:5]

    context = {
        "shifts": shifts_list,
        "zones": zones,
        "confirmed_ids": confirmed_ids,
        "announcements": announcements,
        "q": q,
        "selected_zone": int(zone_id) if zone_id.isdigit() else None,
        "date_from": date_from,
        "date_to": date_to,
        "only_avail": only_avail,
    }
    if request.htmx and request.htmx.target == "shift-board":
        return render(request, "partials/shift_board.html", context)
    return render(request, "shifts/discover.html", context)


@login_required
def shift_detail_view(request, shift_id: int):
    shift = get_object_or_404(shifts_for_user(request.user), pk=shift_id)
    user_signup = Signup.objects.filter(shift=shift, volunteer=request.user).first()
    confirmed_signups = (
        Signup.objects.filter(shift=shift, status=Signup.Status.CONFIRMED)
        .select_related("volunteer", "volunteer__profile")
        .order_by("created_at")
    )
    conflict = None
    if get_user_role(request.user) == UserProfile.Role.VOLUNTEER:
        if not (user_signup and user_signup.status == Signup.Status.CONFIRMED):
            conflict = find_conflicting_signup(request.user, shift)

    announcements = announcements_for_user(request.user).filter(
        Q(shift=shift) | Q(zone=shift.zone) | Q(event=shift.event, zone__isnull=True, shift__isnull=True)
    )[:5]

    return render(
        request,
        "shifts/detail.html",
        {
            "shift": shift,
            "user_signup": user_signup,
            "confirmed_signups": confirmed_signups,
            "conflict": conflict,
            "announcements": announcements,
        },
    )


@role_required(UserProfile.Role.VOLUNTEER)
@require_POST
def claim_seat_view(request, shift_id: int):
    result = claim_seat(request.user, shift_id)
    if request.htmx:
        shift = (
            shifts_for_user(request.user).filter(pk=shift_id).first()
            or Shift.objects.filter(pk=shift_id).first()
        )
        user_signup = Signup.objects.filter(shift_id=shift_id, volunteer=request.user).first()
        confirmed_signups = (
            Signup.objects.filter(shift_id=shift_id, status=Signup.Status.CONFIRMED)
            .select_related("volunteer", "volunteer__profile")
            .order_by("created_at")
        )
        resp = render(
            request,
            "partials/shift_signup_panel.html",
            {
                "shift": shift,
                "user_signup": user_signup,
                "confirmed_signups": confirmed_signups,
                "conflict": find_conflicting_signup(request.user, shift) if shift and not result.ok else None,
                "action_result": result,
            },
            status=200 if result.ok else result.status_code,
        )
        resp["HX-Trigger"] = (
            f'{{"vcToast": {{"message": "{result.message}", "ok": {"true" if result.ok else "false"}}}}}'
        )
        return resp
    if not result.ok:
        return HttpResponse(result.message, status=result.status_code)
    return redirect("shifts:shift_detail", shift_id=shift_id)


@role_required(UserProfile.Role.VOLUNTEER)
@require_POST
def withdraw_signup_view(request, signup_id: int):
    result = withdraw(request.user, signup_id)
    if request.htmx:
        shift = result.shift
        if request.POST.get("source") == "schedule":
            resp = HttpResponse("")
            resp["HX-Trigger"] = (
                f'{{"vcToast": {{"message": "{result.message}", "ok": true, "undoUrl": "/shifts/{shift.pk}/claim/"}}}}'
            )
            return resp
        user_signup = result.signup
        confirmed_signups = (
            Signup.objects.filter(shift=shift, status=Signup.Status.CONFIRMED)
            .select_related("volunteer", "volunteer__profile")
            .order_by("created_at")
        )
        resp = render(
            request,
            "partials/shift_signup_panel.html",
            {
                "shift": shifts_for_user(request.user).filter(pk=shift.pk).first() or shift,
                "user_signup": user_signup,
                "confirmed_signups": confirmed_signups,
                "conflict": find_conflicting_signup(request.user, shift),
                "action_result": result,
            },
        )
        resp["HX-Trigger"] = (
            f'{{"vcToast": {{"message": "{result.message}", "ok": true, "undoUrl": "/shifts/{shift.pk}/claim/"}}}}'
        )
        return resp
    if result.shift:
        return redirect("shifts:shift_detail", shift_id=result.shift.pk)
    return redirect("shifts:my_schedule")


@role_required(UserProfile.Role.VOLUNTEER)
def my_schedule_view(request):
    view_mode = request.GET.get("view", "list")
    signups = list(
        Signup.objects.filter(volunteer=request.user, status=Signup.Status.CONFIRMED)
        .select_related("shift", "shift__event", "shift__zone")
        .order_by("shift__start_at")
    )
    # Detect any conflict days (or overlapping signups)
    conflict_ids = set()
    for i, s1 in enumerate(signups):
        for s2 in signups[i + 1 :]:
            if s1.shift.start_at < s2.shift.end_at and s1.shift.end_at > s2.shift.start_at:
                conflict_ids.add(s1.pk)
                conflict_ids.add(s2.pk)

    today = timezone.localdate()
    week_days = [today + timedelta(days=offset) for offset in range(7)]

    return render(
        request,
        "shifts/my_schedule.html",
        {
            "signups": signups,
            "conflict_ids": conflict_ids,
            "view_mode": view_mode,
            "week_days": week_days,
        },
    )


def download_ics(request, shift_id: int):
    shift = get_object_or_404(Shift, pk=shift_id)
    dtstart = shift.start_at.strftime("%Y%m%dT%H%M%SZ")
    dtend = shift.end_at.strftime("%Y%m%dT%H%M%SZ")
    dtstamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    summary = f"{shift.title} - {shift.zone.name}"
    description = f"Volunteer Shift for {shift.event.title} in zone {shift.zone.name}."
    location = shift.event.location_text or "TBD"

    ics_content = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//VolunteerConnect//Live Shift Planner//EN\r\n"
        "CALSCALE:GREGORIAN\r\n"
        "METHOD:PUBLISH\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:shift-{shift.pk}@volunteerconnect\r\n"
        f"DTSTAMP:{dtstamp}\r\n"
        f"DTSTART:{dtstart}\r\n"
        f"DTEND:{dtend}\r\n"
        f"SUMMARY:{summary}\r\n"
        f"DESCRIPTION:{description}\r\n"
        f"LOCATION:{location}\r\n"
        "STATUS:CONFIRMED\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    response = HttpResponse(ics_content, content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="shift_{shift.pk}.ics"'
    return response


@login_required
@require_POST
def create_broadcast_view(request):
    title = request.POST.get("title", "").strip() or "Broadcast"
    body = request.POST.get("body", "").strip()
    if body:
        from shifts.services import create_announcement
        create_announcement(request.user, title=title, body=body)
    return redirect(request.META.get("HTTP_REFERER", "/"))

