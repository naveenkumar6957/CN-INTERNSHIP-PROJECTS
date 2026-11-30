from django.urls import path
from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("signup/", views.signup_view, name="signup"),
    path("logout/", views.logout_view, name="logout"),
    path("roles/", views.manage_roles_view, name="manage_roles"),
    path("roles/<int:user_id>/change/", views.change_role_view, name="change_role"),
]

