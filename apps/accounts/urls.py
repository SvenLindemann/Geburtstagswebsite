from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("registrieren/", views.register, name="register"),
    path("bestaetigen/<str:token>/", views.verify, name="verify"),
    path("bestaetigung-erneut/", views.resend_verification, name="resend"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("status/", views.status, name="status"),
    path("sprache/", views.set_language, name="set_language"),
    path("passwort-vergessen/", views.password_reset, name="password_reset"),
    path("passwort-vergessen/gesendet/", views.password_reset_done, name="password_reset_done"),
    path("passwort-neu/<uidb64>/<token>/", views.password_reset_confirm, name="password_reset_confirm"),
    path("passwort-neu/fertig/", views.password_reset_complete, name="password_reset_complete"),
    path("passwort-aendern/", views.password_change, name="password_change"),
    path("passwort-aendern/fertig/", views.password_change_done, name="password_change_done"),
]
