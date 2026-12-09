from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from accounts.models import UserProfile
from shifts.models import Event, Shift


class TestUpcomingDemoSeed(TestCase):
    def test_seed_creates_ten_upcoming_events_and_demo_role_accounts(self):
        call_command("seed_demo", verbosity=0)
        call_command("seed_demo", verbosity=0)

        today = timezone.localdate()
        events = Event.objects.all()
        self.assertEqual(events.count(), 10)
        self.assertEqual(
            set(events.values_list("start_date", flat=True)),
            {today + timedelta(days=1)},
        )
        self.assertEqual(
            set(events.values_list("end_date", flat=True)),
            {today + timedelta(days=2)},
        )
        self.assertEqual(Shift.objects.filter(status=Shift.Status.PUBLISHED).count(), 19)
        for shift in Shift.objects.select_related("event"):
            self.assertGreaterEqual(shift.start_at.date(), shift.event.start_date)
            self.assertLessEqual(shift.end_at.date(), shift.event.end_date)

        demo_accounts = {
            "admin1": UserProfile.Role.ADMIN,
            "org1": UserProfile.Role.ORGANIZER,
            "zlead1": UserProfile.Role.ZONE_LEAD,
            "vol1": UserProfile.Role.VOLUNTEER,
        }
        for username, role in demo_accounts.items():
            profile = UserProfile.objects.select_related("user").get(user__username=username)
            self.assertEqual(profile.role, role)
            self.assertTrue(profile.user.check_password("volunteer123"))
