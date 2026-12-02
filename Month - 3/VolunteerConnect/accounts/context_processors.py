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
    return {
        "user_role": role,
        "user_role_label": role_labels.get(role, "Guest"),
    }

