from django.contrib import admin
from .models import Announcement, AuditLog, Event, Shift, Signup, Zone


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("title", "start_date", "end_date", "location_text", "created_by")
    search_fields = ("title", "location_text")


@admin.register(Zone)
class ZoneAdmin(admin.ModelAdmin):
    list_display = ("name", "event", "lead", "color_token")
    list_filter = ("event", "color_token")


@admin.register(Shift)
class ShiftAdmin(admin.ModelAdmin):
    list_display = ("title", "event", "zone", "start_at", "end_at", "capacity", "status")
    list_filter = ("status", "event", "zone")
    search_fields = ("title",)


@admin.register(Signup)
class SignupAdmin(admin.ModelAdmin):
    list_display = ("volunteer", "shift", "status", "created_at")
    list_filter = ("status",)


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("title", "event", "zone", "shift", "created_by", "created_at")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "action", "target_model", "target_id", "result")
    list_filter = ("action", "result")
    readonly_fields = ("created_at",)

