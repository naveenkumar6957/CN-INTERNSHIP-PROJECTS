from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class Event(models.Model):
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    start_date = models.DateField()
    end_date = models.DateField()
    location_text = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_events",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_date", "title"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__gte=F("start_date")),
                name="event_end_gte_start",
            )
        ]

    def __str__(self) -> str:
        return self.title


class Zone(models.Model):
    class ColorToken(models.TextChoices):
        TEAL = "teal", "Teal"
        INDIGO = "indigo", "Indigo"
        AMBER = "amber", "Amber"
        ROSE = "rose", "Rose"
        BLUE = "blue", "Blue"
        LIME = "lime", "Lime"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="zones")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    lead = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="led_zones",
    )
    color_token = models.CharField(
        max_length=16,
        choices=ColorToken.choices,
        default=ColorToken.TEAL,
    )

    class Meta:
        ordering = ["event", "name"]
        constraints = [
            models.UniqueConstraint(fields=["event", "name"], name="unique_zone_per_event")
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.event.title})"


class Shift(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        CANCELLED = "cancelled", "Cancelled"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="shifts")
    zone = models.ForeignKey(Zone, on_delete=models.CASCADE, related_name="shifts")
    title = models.CharField(max_length=160)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    capacity = models.PositiveSmallIntegerField()
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_shifts",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_at", "title"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_at__gt=F("start_at")),
                name="shift_end_gt_start",
            ),
            models.CheckConstraint(
                condition=Q(capacity__gte=1),
                name="shift_capacity_gte_1",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.capacity is not None and self.capacity < 1:
            errors["capacity"] = "Capacity must be at least 1."
        if self.start_at and self.end_at:
            if self.end_at <= self.start_at:
                errors["end_at"] = "End time must be after start time."
            if self.event_id:
                start_d = self.start_at.date()
                end_d = self.end_at.date()
                if start_d < self.event.start_date or end_d > self.event.end_date:
                    errors["start_at"] = "Shift must fall within the event date window."
        if self.zone_id and self.event_id and self.zone.event_id != self.event_id:
            errors["zone"] = "Zone must belong to the selected event."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.title} · {self.zone.name}"

    @property
    def confirmed_count(self) -> int:
        if hasattr(self, "confirmed_signups_count"):
            return self.confirmed_signups_count
        return self.signups.filter(status=Signup.Status.CONFIRMED).count()

    @property
    def fill_pct(self) -> int:
        if not self.capacity:
            return 0
        return min(100, round((self.confirmed_count / self.capacity) * 100))

    @property
    def is_urgent(self) -> bool:
        from datetime import timedelta
        from django.utils import timezone
        now = timezone.now()
        return (
            self.status == self.Status.PUBLISHED
            and now <= self.start_at <= now + timedelta(hours=24)
            and self.fill_pct < 50
        )


class Signup(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        WITHDRAWN = "withdrawn", "Withdrawn"
        WAITLIST = "waitlist", "Waitlist"

    shift = models.ForeignKey(Shift, on_delete=models.CASCADE, related_name="signups")
    volunteer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="shift_signups",
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.CONFIRMED,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["shift", "volunteer"],
                name="unique_signup_per_shift_volunteer",
            )
        ]

    def __str__(self) -> str:
        return f"{self.volunteer.username} -> {self.shift.title} ({self.status})"


class Announcement(models.Model):
    title = models.CharField(max_length=160)
    body = models.TextField()
    event = models.ForeignKey(
        Event, on_delete=models.CASCADE, null=True, blank=True, related_name="announcements"
    )
    zone = models.ForeignKey(
        Zone, on_delete=models.CASCADE, null=True, blank=True, related_name="announcements"
    )
    shift = models.ForeignKey(
        Shift, on_delete=models.CASCADE, null=True, blank=True, related_name="announcements"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="announcements",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = []

    def __str__(self) -> str:
        return self.title


class AuditLog(models.Model):
    class Action(models.TextChoices):
        SIGNUP = "signup", "Signup"
        WITHDRAW = "withdraw", "Withdraw"
        CAPACITY_CHANGE = "capacity_change", "Capacity Change"
        SHIFT_CREATE = "shift_create", "Shift Create"
        SHIFT_UPDATE = "shift_update", "Shift Update"
        ROLE_CHANGE = "role_change", "Role Change"

    class Result(models.TextChoices):
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=32, choices=Action.choices)
    target_model = models.CharField(max_length=64)
    target_id = models.PositiveBigIntegerField()
    old_state = models.JSONField(default=dict, blank=True)
    new_state = models.JSONField(default=dict, blank=True)
    result = models.CharField(max_length=16, choices=Result.choices)
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["target_model", "target_id"], name="audit_target_idx"),
            models.Index(fields=["created_at"], name="audit_created_at_idx"),
        ]

    def __str__(self) -> str:
        actor_name = self.actor.username if self.actor else "system"
        return f"[{self.result}] {actor_name} {self.action} {self.target_model}#{self.target_id}"

