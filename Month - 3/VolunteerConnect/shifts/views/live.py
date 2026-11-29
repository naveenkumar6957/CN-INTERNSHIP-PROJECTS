from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from accounts.models import UserProfile, get_user_role
from shifts.models import AuditLog, Event, Shift, Signup
from shifts.querysets import shifts_for_user


@login_required
def partial_live_pill(request):
    return render(
        request,
        "partials/live_pill.html",
        {
            "seconds_ago": 0,
            "last_success_iso": timezone.now().isoformat(),
        },
    )


@login_required
def partial_shift_board(request):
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

    confirmed_ids = set(
        Signup.objects.filter(
            volunteer=request.user, status=Signup.Status.CONFIRMED
        ).values_list("shift_id", flat=True)
    )
    return render(
        request,
        "partials/shift_board.html",
        {
            "shifts": list(qs.order_by("start_at")),
            "confirmed_ids": confirmed_ids,
        },
    )


@login_required
def partial_activity_ticker(request):
    logs = AuditLog.objects.select_related("actor").order_by("-created_at")[:5]
    return render(request, "partials/activity_ticker.html", {"ticker_logs": logs})


@login_required
def partial_capacity_ring(request, shift_id: int):
    shift = get_object_or_404(shifts_for_user(request.user), pk=shift_id)
    return render(request, "partials/capacity_ring.html", {"shift": shift})


@login_required
def partial_palette_search(request):
    q = request.GET.get("q", "").strip()
    shifts_res = []
    events_res = []
    volunteers_res = []

    if q:
        shifts_res = list(
            shifts_for_user(request.user)
            .filter(Q(title__icontains=q) | Q(zone__name__icontains=q))
            .order_by("start_at")[:5]
        )
        events_res = list(Event.objects.filter(title__icontains=q)[:3])
        if get_user_role(request.user) in (
            UserProfile.Role.ORGANIZER,
            UserProfile.Role.ZONE_LEAD,
            UserProfile.Role.ADMIN,
        ):
            volunteers_res = list(
                User.objects.filter(
                    Q(username__icontains=q)
                    | Q(first_name__icontains=q)
                    | Q(last_name__icontains=q)
                )[:4]
            )

    return render(
        request,
        "partials/palette_results.html",
        {
            "q": q,
            "shifts": shifts_res,
            "events": events_res,
            "volunteers": volunteers_res,
        },
    )

