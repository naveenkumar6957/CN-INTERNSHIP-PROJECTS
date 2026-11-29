import uuid
from django.contrib import admin
from django.shortcuts import render
from django.urls import include, path


def error_403(request, exception=None):
    return render(request, "errors/403.html", status=403)


def error_404(request, exception=None):
    return render(request, "errors/404.html", status=404)


def error_500(request):
    error_id = f"VC-{uuid.uuid4().hex[:8].upper()}"
    return render(request, "errors/500.html", {"error_id": error_id}, status=500)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("", include("shifts.urls")),
]

handler403 = "config.urls.error_403"
handler404 = "config.urls.error_404"
handler500 = "config.urls.error_500"
