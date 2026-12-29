"""Authentication routes (public + token lifecycle)."""
from django.urls import path

from apps.accounts.views import (
    change_password_view,
    login_view,
    me_view,
    register_view,
    TokenRefreshView,
)

urlpatterns = [
    path("login/", login_view, name="auth-login"),
    path("register/", register_view, name="auth-register"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("me/", me_view, name="auth-me"),
    path("change-password/", change_password_view, name="auth-change-password"),
]
