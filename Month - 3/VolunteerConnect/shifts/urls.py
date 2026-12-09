from django.urls import path
from shifts.views import live, organizer, volunteer

app_name = "shifts"

urlpatterns = [
    path("", volunteer.discover_view, name="discover"),
    path("broadcasts/new/", volunteer.create_broadcast_view, name="create_broadcast"),
    path("shifts/<int:shift_id>/", volunteer.shift_detail_view, name="shift_detail"),
    path("shifts/<int:shift_id>/ics/", volunteer.download_ics, name="download_ics"),
    path("shifts/<int:shift_id>/claim/", volunteer.claim_seat_view, name="claim_seat"),
    path("signups/<int:signup_id>/withdraw/", volunteer.withdraw_signup_view, name="withdraw_signup"),
    path("my-schedule/", volunteer.my_schedule_view, name="my_schedule"),
    path("organizer/", organizer.organizer_dashboard_view, name="organizer_dashboard"),
    path("organizer/events/new/", organizer.event_create_view, name="event_new"),
    path("organizer/shifts/new/", organizer.shift_editor_drawer_view, name="shift_new"),
    path("organizer/shifts/<int:shift_id>/edit/", organizer.shift_editor_drawer_view, name="shift_edit"),
    path("organizer/shifts/save/", organizer.shift_save_view, name="shift_create_save"),
    path("organizer/shifts/<int:shift_id>/save/", organizer.shift_save_view, name="shift_edit_save"),
    path("organizer/shifts/<int:shift_id>/capacity/", organizer.shift_capacity_view, name="shift_capacity"),
    path("organizer/announcements/", organizer.post_announcement_view, name="post_announcement"),
    path("roster/", organizer.roster_view, name="roster"),
    path("audit/", organizer.audit_explorer_view, name="audit_explorer"),
    path("partials/live-pill/", live.partial_live_pill, name="partial_live_pill"),
    path("partials/shift-board/", live.partial_shift_board, name="partial_shift_board"),
    path("partials/activity-ticker/", live.partial_activity_ticker, name="partial_activity_ticker"),
    path("partials/capacity-ring/<int:shift_id>/", live.partial_capacity_ring, name="partial_capacity_ring"),
    path("partials/palette-search/", live.partial_palette_search, name="partial_palette_search"),
]
