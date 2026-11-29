from django.conf import settings
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver


class UserProfile(models.Model):
    class Role(models.TextChoices):
        VOLUNTEER = "volunteer", "Volunteer"
        ORGANIZER = "organizer", "Organizer"
        ZONE_LEAD = "zone_lead", "Zone Lead"
        ADMIN = "admin", "Admin"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.VOLUNTEER,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.user.username} ({self.role})"

    @property
    def initials(self) -> str:
        first = (self.user.first_name or self.user.username[:1]).upper()
        last = (self.user.last_name[:1] if self.user.last_name else "").upper()
        return f"{first}{last}" or "U"


def get_user_role(user) -> str:
    if not user or not user.is_authenticated:
        return "anonymous"
    profile = getattr(user, "profile", None)
    if profile is not None:
        return profile.role
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile.role


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def ensure_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.get_or_create(user=instance)

