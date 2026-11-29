from functools import wraps
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from .models import get_user_role


def role_required(*allowed_roles):
    """Enforce server-side role checks; returns 403 template on mismatch."""
    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            role = get_user_role(request.user)
            if role not in allowed_roles:
                return render(
                    request,
                    "errors/403.html",
                    {
                        "required_roles": allowed_roles,
                        "current_role": role,
                    },
                    status=403,
                )
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator

