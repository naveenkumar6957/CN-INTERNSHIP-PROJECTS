"""
Tests 1–9: Business-rule unit tests for shifts/services.py
Tests 10–12: Role-enforcement view tests
Test 3: TransactionTestCase for concurrent last-seat race.
"""
import threading
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserProfile
from shifts.models import AuditLog, Event, Shift, Signup, Zone
from shifts.services import claim_seat, set_capacity, update_shift, withdraw

from .helpers import make_event, make_shift, make_user, make_zone


# ---------------------------------------------------------------------------
# Test 1 – Signup happy path
# ---------------------------------------------------------------------------
class Test01SignupHappy(TestCase):
    def setUp(self):
        self.vol = make_user("vol_t1", UserProfile.Role.VOLUNTEER)
        self.org = make_user("org_t1", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.shift = make_shift(self.ev, self.zone, self.org, capacity=5)

    def test_signup_happy(self):
        result = claim_seat(self.vol, self.shift.pk)
        assert result.ok, result.message
        assert result.signup is not None
        assert result.signup.status == Signup.Status.CONFIRMED
        # AuditLog accepted entry created
        log = AuditLog.objects.filter(
            actor=self.vol,
            action=AuditLog.Action.SIGNUP,
            result=AuditLog.Result.ACCEPTED,
        ).first()
        assert log is not None


# ---------------------------------------------------------------------------
# Test 2 – Full shift rejects signup
# ---------------------------------------------------------------------------
class Test02FullRejects(TestCase):
    def setUp(self):
        self.org = make_user("org_t2", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.shift = make_shift(self.ev, self.zone, self.org, capacity=1)
        # Fill the seat
        self.vol_a = make_user("vol_t2a", UserProfile.Role.VOLUNTEER)
        self.vol_b = make_user("vol_t2b", UserProfile.Role.VOLUNTEER)
        claim_seat(self.vol_a, self.shift.pk)

    def test_full_shift_rejects(self):
        result = claim_seat(self.vol_b, self.shift.pk)
        assert not result.ok
        assert result.status_code == 409
        # Rejected audit log
        log = AuditLog.objects.filter(
            action=AuditLog.Action.SIGNUP,
            result=AuditLog.Result.REJECTED,
        ).first()
        assert log is not None


# ---------------------------------------------------------------------------
# Test 3 – Concurrent last-seat race (TransactionTestCase, 2 threads, one wins)
# ---------------------------------------------------------------------------
class Test03ConcurrentLastSeat(TransactionTestCase):
    def setUp(self):
        self.org = make_user("org_t3", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.shift = make_shift(self.ev, self.zone, self.org, capacity=1)
        self.vol_a = make_user("vol_t3a", UserProfile.Role.VOLUNTEER)
        self.vol_b = make_user("vol_t3b", UserProfile.Role.VOLUNTEER)

    def test_concurrent_last_seat_one_wins(self):
        results = []

        def try_claim(user):
            r = claim_seat(user, self.shift.pk)
            results.append(r)

        t1 = threading.Thread(target=try_claim, args=(self.vol_a,))
        t2 = threading.Thread(target=try_claim, args=(self.vol_b,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        confirmed = Signup.objects.filter(
            shift=self.shift, status=Signup.Status.CONFIRMED
        ).count()
        assert confirmed == 1, f"Expected 1 confirmed, got {confirmed}"
        wins = sum(1 for r in results if r.ok)
        losses = sum(1 for r in results if not r.ok)
        assert wins == 1, f"Expected exactly 1 winner, got {wins}"
        assert losses == 1, f"Expected exactly 1 loser, got {losses}"


# ---------------------------------------------------------------------------
# Test 4 – Overlap rejected (BR-02)
# ---------------------------------------------------------------------------
class Test04OverlapRejects(TestCase):
    def setUp(self):
        self.org = make_user("org_t4", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.vol = make_user("vol_t4", UserProfile.Role.VOLUNTEER)
        # First shift 10:00–12:00
        self.shift_a = make_shift(self.ev, self.zone, self.org, start_offset_hours=25, duration_hours=2)
        # Overlapping shift 11:00–13:00
        self.shift_b = make_shift(self.ev, self.zone, self.org, start_offset_hours=26, duration_hours=2)

    def test_overlap_rejects(self):
        r1 = claim_seat(self.vol, self.shift_a.pk)
        assert r1.ok, r1.message
        r2 = claim_seat(self.vol, self.shift_b.pk)
        assert not r2.ok
        assert "Overlaps" in r2.message


# ---------------------------------------------------------------------------
# Test 5 – Back-to-back allowed (BR-02 edge case)
# ---------------------------------------------------------------------------
class Test05BackToBackAllowed(TestCase):
    def setUp(self):
        self.org = make_user("org_t5", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.vol = make_user("vol_t5", UserProfile.Role.VOLUNTEER)
        self.shift_a = make_shift(self.ev, self.zone, self.org, start_offset_hours=25, duration_hours=2)
        # Exactly back-to-back: starts when shift_a ends
        now = timezone.now()
        start_b = now + timedelta(hours=27)  # = shift_a end_at
        end_b = start_b + timedelta(hours=2)
        self.shift_b = Shift.objects.create(
            event=self.ev, zone=self.zone, title="Shift-bb",
            start_at=start_b, end_at=end_b, capacity=5,
            status=Shift.Status.PUBLISHED, created_by=self.org,
        )

    def test_back_to_back_allowed(self):
        r1 = claim_seat(self.vol, self.shift_a.pk)
        assert r1.ok, r1.message
        r2 = claim_seat(self.vol, self.shift_b.pk)
        assert r2.ok, f"Back-to-back should be allowed: {r2.message}"


# ---------------------------------------------------------------------------
# Test 6 – Duplicate idempotent (BR-03)
# ---------------------------------------------------------------------------
class Test06DuplicateIdempotent(TestCase):
    def setUp(self):
        self.org = make_user("org_t6", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.vol = make_user("vol_t6", UserProfile.Role.VOLUNTEER)
        self.shift = make_shift(self.ev, self.zone, self.org, capacity=5)

    def test_duplicate_idempotent(self):
        r1 = claim_seat(self.vol, self.shift.pk)
        assert r1.ok
        r2 = claim_seat(self.vol, self.shift.pk)
        assert r2.ok, "Second claim should be idempotent ok"
        assert r2.message in ("You are already signed up for this shift.",
                              f"Seat confirmed for {self.shift.title}.")
        count = Signup.objects.filter(
            shift=self.shift, volunteer=self.vol, status=Signup.Status.CONFIRMED
        ).count()
        assert count == 1


# ---------------------------------------------------------------------------
# Test 7 – Withdraw idempotent (BR-09)
# ---------------------------------------------------------------------------
class Test07WithdrawIdempotent(TestCase):
    def setUp(self):
        self.org = make_user("org_t7", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.vol = make_user("vol_t7", UserProfile.Role.VOLUNTEER)
        self.shift = make_shift(self.ev, self.zone, self.org, capacity=5)
        r = claim_seat(self.vol, self.shift.pk)
        self.signup_id = r.signup.pk

    def test_withdraw_idempotent(self):
        r1 = withdraw(self.vol, self.signup_id)
        assert r1.ok
        assert r1.signup.status == Signup.Status.WITHDRAWN
        r2 = withdraw(self.vol, self.signup_id)
        assert r2.ok, "Second withdraw should be idempotent"
        # Should NOT create a second accepted audit row for the same withdraw
        accepted_withdraw_logs = AuditLog.objects.filter(
            actor=self.vol,
            action=AuditLog.Action.WITHDRAW,
            result=AuditLog.Result.ACCEPTED,
        ).count()
        assert accepted_withdraw_logs == 1, f"Expected 1 accepted withdraw audit, got {accepted_withdraw_logs}"


# ---------------------------------------------------------------------------
# Test 8 – Capacity reduce below enrolled → rejected + audited (BR-04)
# ---------------------------------------------------------------------------
class Test08CapacityReduceBelowEnrolled(TestCase):
    def setUp(self):
        self.org = make_user("org_t8", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.shift = make_shift(self.ev, self.zone, self.org, capacity=5)
        # Enroll 3 volunteers
        for i in range(3):
            v = make_user(f"vol_t8_{i}", UserProfile.Role.VOLUNTEER)
            claim_seat(v, self.shift.pk)

    def test_capacity_reduce_below_enrolled_rejected(self):
        result = set_capacity(self.org, self.shift.pk, 2)
        assert not result.ok, "Should reject capacity below enrolled count"
        assert result.status_code == 400
        # Rejected audit log
        log = AuditLog.objects.filter(
            action=AuditLog.Action.CAPACITY_CHANGE,
            result=AuditLog.Result.REJECTED,
        ).first()
        assert log is not None
        # Signups NOT dropped
        self.shift.refresh_from_db()
        assert self.shift.capacity == 5


# ---------------------------------------------------------------------------
# Test 9 – Capacity reduce above enrolled → accepted + audited (BR-04)
# ---------------------------------------------------------------------------
class Test09CapacityReduceAboveEnrolled(TestCase):
    def setUp(self):
        self.org = make_user("org_t9", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.shift = make_shift(self.ev, self.zone, self.org, capacity=10)
        for i in range(3):
            v = make_user(f"vol_t9_{i}", UserProfile.Role.VOLUNTEER)
            claim_seat(v, self.shift.pk)

    def test_capacity_reduce_above_enrolled_accepted(self):
        result = set_capacity(self.org, self.shift.pk, 5)
        assert result.ok, result.message
        self.shift.refresh_from_db()
        assert self.shift.capacity == 5
        log = AuditLog.objects.filter(
            action=AuditLog.Action.CAPACITY_CHANGE,
            result=AuditLog.Result.ACCEPTED,
        ).first()
        assert log is not None


# ---------------------------------------------------------------------------
# Test 10 – Volunteer forbidden on organizer endpoints (§6)
# ---------------------------------------------------------------------------
class Test10VolForbiddenOnOrgEndpoints(TestCase):
    def setUp(self):
        self.vol = make_user("vol_t10", UserProfile.Role.VOLUNTEER)
        self.org = make_user("org_t10", UserProfile.Role.ORGANIZER)
        self.ev = make_event(self.org)
        self.zone = make_zone(self.ev)
        self.shift = make_shift(self.ev, self.zone, self.org)
        self.client = Client(HTTP_HOST="localhost")
        self.client.login(username="vol_t10", password="pass")

    def test_vol_forbidden_organizer_dashboard(self):
        resp = self.client.get(reverse("shifts:organizer_dashboard"))
        assert resp.status_code == 403

    def test_vol_forbidden_shift_edit(self):
        resp = self.client.get(reverse("shifts:shift_edit", args=[self.shift.pk]))
        assert resp.status_code == 403

    def test_vol_forbidden_roster(self):
        resp = self.client.get(reverse("shifts:roster"))
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Test 11 – Zone lead forbidden on other zone (BR-07)
# ---------------------------------------------------------------------------
class Test11ZoneLeadForbiddenCrossZone(TestCase):
    def setUp(self):
        self.org = make_user("org_t11", UserProfile.Role.ORGANIZER)
        self.lead_a = make_user("zlead_t11a", UserProfile.Role.ZONE_LEAD)
        self.ev = make_event(self.org)
        self.zone_a = make_zone(self.ev, name="Zone-A", lead=self.lead_a)
        self.zone_b = make_zone(self.ev, name="Zone-B", lead=None)
        self.client = Client(HTTP_HOST="localhost")
        self.client.login(username="zlead_t11a", password="pass")

    def test_zlead_forbidden_on_other_zone_roster(self):
        resp = self.client.get(reverse("shifts:roster") + f"?zone={self.zone_b.pk}")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Test 12 – Anonymous redirected to login
# ---------------------------------------------------------------------------
class Test12AnonymousRedirected(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="localhost")

    def test_anon_discover_redirects(self):
        resp = self.client.get(reverse("shifts:discover"))
        assert resp.status_code == 302
        assert "/accounts/login/" in resp["Location"]

    def test_anon_schedule_redirects(self):
        resp = self.client.get(reverse("shifts:my_schedule"))
        assert resp.status_code == 302
        assert "/accounts/login/" in resp["Location"]

    def test_anon_organizer_redirects(self):
        resp = self.client.get(reverse("shifts:organizer_dashboard"))
        assert resp.status_code == 302
        assert "/accounts/login/" in resp["Location"]


class TestShiftEditorWorkflows(TestCase):
    def setUp(self):
        self.org = make_user("org_shift_editor", UserProfile.Role.ORGANIZER)
        self.admin = make_user("admin_shift_editor", UserProfile.Role.ADMIN)
        self.volunteer = make_user("vol_shift_editor", UserProfile.Role.VOLUNTEER)
        self.event = make_event(self.org)
        self.zone = make_zone(self.event, name="Main Crew")
        self.client = Client(HTTP_HOST="localhost")

    def test_organizer_can_create_shift_from_available_event_and_zone(self):
        self.client.login(username=self.org.username, password="pass")
        editor = self.client.get(reverse("shifts:shift_new"))
        self.assertContains(editor, f'value="{self.event.pk}"')
        self.assertContains(editor, f'{self.zone.name} ({self.event.title})')

        start = timezone.localdate() + timedelta(days=1)
        response = self.client.post(
            reverse("shifts:shift_create_save"),
            {
                "event_id": self.event.pk,
                "zone_id": self.zone.pk,
                "title": "Welcome volunteers",
                "start_at": f"{start.isoformat()}T10:00",
                "end_at": f"{start.isoformat()}T12:00",
                "capacity": "8",
                "status": Shift.Status.PUBLISHED,
            },
        )

        self.assertRedirects(response, reverse("shifts:organizer_dashboard"))
        self.assertTrue(
            Shift.objects.filter(
                event=self.event,
                zone=self.zone,
                title="Welcome volunteers",
                created_by=self.org,
            ).exists()
        )

    def test_admin_can_edit_shift_and_move_it_to_another_event(self):
        other_event = Event.objects.create(
            title="Second event",
            start_date=timezone.localdate(),
            end_date=timezone.localdate() + timedelta(days=3),
            created_by=self.org,
        )
        other_zone = make_zone(other_event, name="Second crew")
        shift = make_shift(self.event, self.zone, self.org)
        self.client.login(username=self.admin.username, password="pass")

        editor = self.client.get(reverse("shifts:shift_edit", args=[shift.pk]))
        self.assertContains(editor, f'value="{self.event.pk}"')
        self.assertContains(editor, f'{other_zone.name} ({other_event.title})')

        start = timezone.localdate() + timedelta(days=1)
        response = self.client.post(
            reverse("shifts:shift_edit_save", args=[shift.pk]),
            {
                "event_id": other_event.pk,
                "zone_id": other_zone.pk,
                "title": "Updated welcome shift",
                "start_at": f"{start.isoformat()}T10:00",
                "end_at": f"{start.isoformat()}T12:00",
                "capacity": "8",
                "status": Shift.Status.PUBLISHED,
            },
        )

        self.assertRedirects(response, reverse("shifts:organizer_dashboard"))
        shift.refresh_from_db()
        self.assertEqual(shift.event, other_event)
        self.assertEqual(shift.zone, other_zone)

    def test_invalid_shift_window_renders_the_form_error(self):
        shift = make_shift(self.event, self.zone, self.org)
        self.client.login(username=self.org.username, password="pass")
        outside_window = timezone.localdate() + timedelta(days=10)

        response = self.client.post(
            reverse("shifts:shift_edit_save", args=[shift.pk]),
            {
                "event_id": self.event.pk,
                "zone_id": self.zone.pk,
                "title": shift.title,
                "start_at": f"{outside_window.isoformat()}T10:00",
                "end_at": f"{outside_window.isoformat()}T12:00",
                "capacity": str(shift.capacity),
                "status": shift.status,
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Shift must fall within the event date window.", status_code=400)
        self.assertContains(response, "id_event", status_code=400)

    def test_organizer_cannot_move_a_shift_to_another_organizers_event(self):
        other_org = make_user("other_shift_editor", UserProfile.Role.ORGANIZER)
        other_event = make_event(other_org)
        other_zone = make_zone(other_event, name="Other crew")
        shift = make_shift(self.event, self.zone, self.org)

        result = update_shift(
            self.org,
            shift.pk,
            event=other_event,
            zone=other_zone,
        )

        self.assertFalse(result.ok)
        self.assertEqual(result.status_code, 403)
        shift.refresh_from_db()
        self.assertEqual(shift.event, self.event)

    def test_event_setup_creates_an_event_and_first_zone(self):
        self.client.login(username=self.org.username, password="pass")
        start = timezone.localdate() + timedelta(days=1)
        response = self.client.post(
            reverse("shifts:event_new"),
            {
                "title": "New volunteer event",
                "description": "A test event",
                "start_date": start.isoformat(),
                "end_date": (start + timedelta(days=1)).isoformat(),
                "location_text": "Community Hall",
                "zone_name": "Welcome desk",
                "zone_description": "Greet arriving volunteers",
            },
        )

        self.assertRedirects(response, reverse("shifts:organizer_dashboard"))
        event = Event.objects.get(title="New volunteer event")
        self.assertEqual(event.created_by, self.org)
        self.assertTrue(Zone.objects.filter(event=event, name="Welcome desk").exists())

