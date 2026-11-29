from datetime import timedelta
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from accounts.models import UserProfile
from shifts.models import Announcement, AuditLog, Event, Shift, Signup, Zone


class Command(BaseCommand):
    help = "Idempotently seed synthetic demo data for VolunteerConnect – Live Shift Planner"

    @transaction.atomic
    def handle(self, *args, **options):
        now = timezone.now().replace(minute=0, second=0, microsecond=0)
        today = now.date()

        hashed_pw = make_password("demo-password-123")

        def upsert_user(username, first_name, last_name, role):
            user, created = User.objects.get_or_create(
                username=username,
                defaults={
                    "first_name": first_name,
                    "last_name": last_name,
                    "email": f"{username}@example.org",
                    "password": hashed_pw,
                    "is_staff": role == UserProfile.Role.ADMIN,
                    "is_superuser": role == UserProfile.Role.ADMIN,
                },
            )
            profile, _ = UserProfile.objects.get_or_create(user=user)
            if profile.role != role:
                profile.role = role
                profile.save(update_fields=["role"])
            return user

        admin_user = upsert_user("admin1", "Asha", "Nair", UserProfile.Role.ADMIN)
        org1 = upsert_user("org1", "Rohan", "Mehta", UserProfile.Role.ORGANIZER)
        org2 = upsert_user("org2", "Meera", "Kulkarni", UserProfile.Role.ORGANIZER)
        zlead1 = upsert_user("zlead1", "Kabir", "Shah", UserProfile.Role.ZONE_LEAD)
        zlead2 = upsert_user("zlead2", "Divya", "Iyer", UserProfile.Role.ZONE_LEAD)

        vol_names = [
            ("vol1", "Priya", "Verma"),
            ("vol2", "Arjun", "Rao"),
            ("vol3", "Neha", "Kapoor"),
            ("vol4", "Vikram", "Joshi"),
            ("vol5", "Sanya", "Bhat"),
            ("vol6", "Karan", "Malhotra"),
            ("vol7", "Ananya", "Sen"),
            ("vol8", "Dev", "Patel"),
            ("vol9", "Ishita", "Desai"),
            ("vol10", "Nikhil", "Menon"),
            ("vol11", "Tara", "Bose"),
            ("vol12", "Siddharth", "Goyal"),
        ]
        volunteers = [
            upsert_user(u, fn, ln, UserProfile.Role.VOLUNTEER) for u, fn, ln in vol_names
        ]
        self.stdout.write("Seeded users...")

        ev1, _ = Event.objects.get_or_create(
            title="City Food & Relief Drive",
            defaults={
                "description": "Weekend community kitchen, parcel packing, and neighborhood dispatch.",
                "start_date": today,
                "end_date": today + timedelta(days=5),
                "location_text": "Civic Center Hall A",
                "created_by": org1,
            },
        )
        ev2, _ = Event.objects.get_or_create(
            title="Riverfront Cleanup & Tree Care",
            defaults={
                "description": "Guided shoreline cleanup, sorting station, and sapling watering.",
                "start_date": today + timedelta(days=1),
                "end_date": today + timedelta(days=7),
                "location_text": "East Riverfront Park",
                "created_by": org2,
            },
        )

        zone_specs = [
            (ev1, "Kitchen", "Meal prep and hot packaging.", zlead1, Zone.ColorToken.TEAL),
            (ev1, "Packing Bay", "Dry ration sorting and sealing.", zlead1, Zone.ColorToken.INDIGO),
            (ev1, "Dispatch Desk", "Volunteer check-in and route handoff.", zlead2, Zone.ColorToken.AMBER),
            (ev2, "North Bank", "Shoreline debris collection.", zlead2, Zone.ColorToken.BLUE),
            (ev2, "Sorting Hub", "Recyclables and compost separation.", zlead1, Zone.ColorToken.LIME),
            (ev2, "First Aid & Hydration", "Water refill and shade tent.", zlead2, Zone.ColorToken.ROSE),
        ]
        zones = {}
        for ev, name, desc, lead, color in zone_specs:
            z, _ = Zone.objects.update_or_create(
                event=ev,
                name=name,
                defaults={"description": desc, "lead": lead, "color_token": color},
            )
            zones[name] = z

        base_day = now + timedelta(days=1)
        shift_specs = [
            # 14 shifts: mix of published, draft, cancelled, some full, deliberate overlap pair
            (ev1, zones["Kitchen"], "Kitchen · Shift A", base_day.replace(hour=9), base_day.replace(hour=11), 6, Shift.Status.PUBLISHED, org1),
            (ev1, zones["Kitchen"], "Kitchen · Shift B", base_day.replace(hour=11), base_day.replace(hour=13), 5, Shift.Status.PUBLISHED, org1),
            (ev1, zones["Packing Bay"], "Packing · Overlap Morning", base_day.replace(hour=10), base_day.replace(hour=12), 4, Shift.Status.PUBLISHED, org1),
            (ev1, zones["Packing Bay"], "Packing · Afternoon", base_day.replace(hour=14), base_day.replace(hour=17), 6, Shift.Status.PUBLISHED, org1),
            (ev1, zones["Dispatch Desk"], "Dispatch · Early Check-in", base_day.replace(hour=8), base_day.replace(hour=10), 3, Shift.Status.PUBLISHED, org1),
            (ev1, zones["Dispatch Desk"], "Dispatch · Evening Close", (base_day + timedelta(days=1)).replace(hour=16), (base_day + timedelta(days=1)).replace(hour=19), 4, Shift.Status.PUBLISHED, org1),
            (ev1, zones["Kitchen"], "Kitchen · Day 2 Prep", (base_day + timedelta(days=1)).replace(hour=9), (base_day + timedelta(days=1)).replace(hour=12), 8, Shift.Status.DRAFT, org1),
            (ev1, zones["Packing Bay"], "Packing · Cancelled Rain Slot", (base_day + timedelta(days=2)).replace(hour=10), (base_day + timedelta(days=2)).replace(hour=12), 5, Shift.Status.CANCELLED, org1),
            (ev2, zones["North Bank"], "North Bank · Sweep 1", (base_day + timedelta(days=1)).replace(hour=8), (base_day + timedelta(days=1)).replace(hour=11), 5, Shift.Status.PUBLISHED, org2),
            (ev2, zones["North Bank"], "North Bank · Sweep 2", (base_day + timedelta(days=2)).replace(hour=9), (base_day + timedelta(days=2)).replace(hour=12), 6, Shift.Status.PUBLISHED, org2),
            (ev2, zones["Sorting Hub"], "Sorting · Morning Crew", (base_day + timedelta(days=1)).replace(hour=10), (base_day + timedelta(days=1)).replace(hour=13), 4, Shift.Status.PUBLISHED, org2),
            (ev2, zones["Sorting Hub"], "Sorting · Afternoon Crew", (base_day + timedelta(days=2)).replace(hour=13), (base_day + timedelta(days=2)).replace(hour=16), 5, Shift.Status.PUBLISHED, org2),
            (ev2, zones["First Aid & Hydration"], "Hydration · Station A", (base_day + timedelta(days=1)).replace(hour=9), (base_day + timedelta(days=1)).replace(hour=13), 3, Shift.Status.PUBLISHED, org2),
            (ev2, zones["First Aid & Hydration"], "Hydration · Draft Backup", (base_day + timedelta(days=3)).replace(hour=9), (base_day + timedelta(days=3)).replace(hour=12), 4, Shift.Status.DRAFT, org2),
        ]

        shifts = {}
        for ev, zn, title, s_at, e_at, cap, status, creator in shift_specs:
            sh, _ = Shift.objects.get_or_create(
                event=ev,
                zone=zn,
                title=title,
                defaults={
                    "start_at": s_at,
                    "end_at": e_at,
                    "capacity": cap,
                    "status": status,
                    "created_by": creator,
                },
            )
            shifts[title] = sh

        # ~30 signups, making Kitchen · Shift B nearly full (4/5) and Dispatch · Early Check-in full (3/3)
        signup_pairs = [
            ("Kitchen · Shift A", volunteers[0]),
            ("Kitchen · Shift A", volunteers[1]),
            ("Kitchen · Shift A", volunteers[2]),
            ("Kitchen · Shift A", volunteers[3]),
            ("Kitchen · Shift B", volunteers[0]),  # Back-to-back with Shift A
            ("Kitchen · Shift B", volunteers[4]),
            ("Kitchen · Shift B", volunteers[5]),
            ("Kitchen · Shift B", volunteers[6]),
            ("Packing · Overlap Morning", volunteers[7]),
            ("Packing · Overlap Morning", volunteers[8]),
            ("Packing · Afternoon", volunteers[1]),
            ("Packing · Afternoon", volunteers[2]),
            ("Packing · Afternoon", volunteers[9]),
            ("Dispatch · Early Check-in", volunteers[10]),
            ("Dispatch · Early Check-in", volunteers[11]),
            ("Dispatch · Early Check-in", volunteers[4]),  # Full 3/3
            ("Dispatch · Evening Close", volunteers[0]),
            ("Dispatch · Evening Close", volunteers[3]),
            ("North Bank · Sweep 1", volunteers[1]),
            ("North Bank · Sweep 1", volunteers[5]),
            ("North Bank · Sweep 1", volunteers[6]),
            ("North Bank · Sweep 2", volunteers[7]),
            ("North Bank · Sweep 2", volunteers[8]),
            ("Sorting · Morning Crew", volunteers[9]),
            ("Sorting · Morning Crew", volunteers[10]),
            ("Sorting · Morning Crew", volunteers[11]),
            ("Sorting · Afternoon Crew", volunteers[2]),
            ("Sorting · Afternoon Crew", volunteers[3]),
            ("Hydration · Station A", volunteers[4]),
            ("Hydration · Station A", volunteers[5]),
        ]
        for title, vol in signup_pairs:
            Signup.objects.get_or_create(
                shift=shifts[title],
                volunteer=vol,
                defaults={"status": Signup.Status.CONFIRMED},
            )
        self.stdout.write("Seeded signups...")

        ann_specs = [
            ("Bring reusable water bottles", "Refill stations are set up near Kitchen and Dispatch Desk.", ev1, None, None, org1),
            ("Kitchen hygiene briefing", "Arrive 10 minutes early for hairnet and glove check.", None, zones["Kitchen"], None, zlead1),
            ("Packing Bay pallet arrival", "Dry ration pallets arrive at 13:45 sharp.", None, zones["Packing Bay"], None, zlead1),
            ("Riverfront footwear note", "Closed-toe shoes required on North Bank.", ev2, None, None, org2),
            ("Sorting Hub color bins", "Blue for plastics, green for compostables.", None, zones["Sorting Hub"], None, zlead1),
            ("Shift B extra aprons", "Extra aprons stored in bin #3 behind counter.", None, None, shifts["Kitchen · Shift B"], org1),
        ]
        for title, body, ev, zn, sh, creator in ann_specs:
            Announcement.objects.get_or_create(
                title=title,
                defaults={
                    "body": body,
                    "event": ev,
                    "zone": zn,
                    "shift": sh,
                    "created_by": creator,
                },
            )

        if AuditLog.objects.count() < 6:
            seed_logs = [
                (volunteers[0], AuditLog.Action.SIGNUP, "Shift", shifts["Kitchen · Shift B"].pk, {}, {"status": "confirmed"}, AuditLog.Result.ACCEPTED, "Priya joined Kitchen · Shift B"),
                (volunteers[4], AuditLog.Action.SIGNUP, "Shift", shifts["Dispatch · Early Check-in"].pk, {}, {"status": "confirmed"}, AuditLog.Result.ACCEPTED, "Sanya joined Dispatch · Early Check-in"),
                (org1, AuditLog.Action.SHIFT_UPDATE, "Shift", shifts["Kitchen · Shift A"].pk, {"status": "draft"}, {"status": "published"}, AuditLog.Result.ACCEPTED, "Published Kitchen · Shift A"),
                (volunteers[7], AuditLog.Action.SIGNUP, "Shift", shifts["Packing · Overlap Morning"].pk, {}, {"status": "confirmed"}, AuditLog.Result.ACCEPTED, "Dev joined Packing · Overlap Morning"),
                (org2, AuditLog.Action.CAPACITY_CHANGE, "Shift", shifts["North Bank · Sweep 2"].pk, {"capacity": 5}, {"capacity": 6}, AuditLog.Result.ACCEPTED, "Increased North Bank capacity"),
                (admin_user, AuditLog.Action.ROLE_CHANGE, "UserProfile", zlead1.profile.pk, {"role": "volunteer"}, {"role": "zone_lead"}, AuditLog.Result.ACCEPTED, "Assigned Kabir as Zone Lead"),
            ]
            for actor, action, tm, tid, old_s, new_s, res, reason in seed_logs:
                AuditLog.objects.create(
                    actor=actor,
                    action=action,
                    target_model=tm,
                    target_id=tid,
                    old_state=old_s,
                    new_state=new_s,
                    result=res,
                    reason=reason,
                )

        self.stdout.write(self.style.SUCCESS("seed_demo completed idempotently."))

