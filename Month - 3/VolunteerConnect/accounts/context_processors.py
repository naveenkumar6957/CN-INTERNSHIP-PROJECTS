from django.templatetags.static import static
from .models import get_user_role


def role_context(request):
    role = get_user_role(request.user)
    role_labels = {
        "volunteer": "Volunteer",
        "organizer": "Organizer",
        "zone_lead": "Zone Lead",
        "admin": "Admin",
        "anonymous": "Guest",
    }
    bg_map = {
        "admin": static("img/bg-admin.jpg"),
        "organizer": static("img/bg-organizer.jpg"),
        "volunteer": static("img/bg-volunteer.jpg"),
        "zone_lead": static("img/bg-zonelead.jpg"),
    }
    user_bg_image = bg_map.get(role, static("img/bg-volunteer.jpg"))
    return {
        "user_role": role,
        "user_role_label": role_labels.get(role, "Guest"),
        "user_bg_image": user_bg_image,
    }

