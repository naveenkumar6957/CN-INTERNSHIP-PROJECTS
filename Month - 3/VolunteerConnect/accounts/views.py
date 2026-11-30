from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST
from .decorators import role_required
from .forms import SignUpForm
from .models import UserProfile, get_user_role


def role_home_url(role: str) -> str:
    if role == UserProfile.Role.ORGANIZER:
        return "/organizer/"
    if role == UserProfile.Role.ZONE_LEAD:
        return "/roster/"
    if role == UserProfile.Role.ADMIN:
        return "/audit/"
    return "/"


def signup_view(request):
    if request.user.is_authenticated:
        return redirect(role_home_url(get_user_role(request.user)))

    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            role = form.cleaned_data.get("role", UserProfile.Role.VOLUNTEER)
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.role = role
            profile.save(update_fields=["role", "updated_at"])
            return redirect("accounts:login")
    else:
        form = SignUpForm()

    return render(request, "accounts/signup.html", {"form": form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect(role_home_url(get_user_role(request.user)))

    error = None
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            next_url = request.POST.get("next") or request.GET.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            return redirect(role_home_url(get_user_role(user)))
        error = "Invalid username or password."

    return render(
        request,
        "accounts/login.html",
        {
            "error": error,
            "next": request.GET.get("next", ""),
        },
    )


@require_POST
def logout_view(request):
    logout(request)
    return redirect("accounts:login")


@role_required(UserProfile.Role.ADMIN)
def manage_roles_view(request):
    profiles = UserProfile.objects.select_related("user").order_by("user__username")
    return render(
        request,
        "accounts/roles.html",
        {
            "profiles": profiles,
            "roles": UserProfile.Role.choices,
        },
    )


@role_required(UserProfile.Role.ADMIN)
@require_POST
def change_role_view(request, user_id: int):
    from shifts.models import AuditLog

    new_role = request.POST.get("role", "").strip()
    valid_roles = {choice[0] for choice in UserProfile.Role.choices}
    if new_role not in valid_roles:
        return HttpResponseBadRequest("Invalid role")

    target_user = User.objects.filter(pk=user_id).first()
    if not target_user:
        return render(request, "errors/404.html", status=404)

    profile, _ = UserProfile.objects.get_or_create(user=target_user)
    old_role = profile.role
    if old_role != new_role:
        profile.role = new_role
        profile.save(update_fields=["role", "updated_at"])
        AuditLog.objects.create(
            actor=request.user,
            action=AuditLog.Action.ROLE_CHANGE,
            target_model="UserProfile",
            target_id=profile.pk,
            old_state={"role": old_role},
            new_state={"role": new_role},
            result=AuditLog.Result.ACCEPTED,
            reason=f"Role changed for {target_user.username}",
        )
    return redirect("accounts:manage_roles")

