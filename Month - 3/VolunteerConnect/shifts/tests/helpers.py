"""
Shared test fixtures and helpers for VolunteerConnect – Live Shift Planner tests.
"""
from datetime import timedelta
from django.contrib.auth.models import User
from django.utils import timezone
from accounts.models import UserProfile
from shifts.models import Event, Shift, Zone


def make_user(username, role=UserProfile.Role.VOLUNTEER, password="pass"):
    u, _ = User.objects.get_or_create(
        username=username,
        defaults={"email": f"{username}@example.com",
                  "first_name": username.capitalize()},
    )
    u.set_password(password)
    u.save()
    p, _ = UserProfile.objects.get_or_create(user=u)
    if p.role != role:
        p.role = role
        p.save()
    return u


def make_event(organizer, offset_days=1):
    now = timezone.now().date()
    return Event.objects.create(
        title=f"Event-{organizer.username}-{offset_days}",
        start_date=now,
        end_date=now + timedelta(days=offset_days + 5),
        location_text="Test Hall",
        created_by=organizer,
    )


def make_zone(event, name="Alpha", lead=None):
    return Zone.objects.create(
        event=event,
        name=name,
        color_token="teal",
        lead=lead,
    )


def make_shift(event, zone, organizer, start_offset_hours=25, duration_hours=2,
               capacity=5, status=Shift.Status.PUBLISHED):
    now = timezone.now()
    start = now + timedelta(hours=start_offset_hours)
    end = start + timedelta(hours=duration_hours)
    return Shift.objects.create(
        event=event,
        zone=zone,
        title=f"Shift-{start_offset_hours}h",
        start_at=start,
        end_at=end,
        capacity=capacity,
        status=status,
        created_by=organizer,
    )

