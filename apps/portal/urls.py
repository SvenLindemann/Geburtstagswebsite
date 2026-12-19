from django.urls import path

from . import views

app_name = "portal"

urlpatterns = [
    path("", views.landing, name="landing"),
    path("start/", views.home, name="home"),
    path("einladung/", views.invitation, name="invitation"),
    path("einladung/bild/", views.invitation_image, name="invitation_image"),
    path("wochenende/", views.weekend, name="weekend"),
    path("info/<slug:section>/", views.info_page, name="info"),
    path("meine-angaben/", views.my_data, name="my_data"),
    path("meine-angaben/person/<int:person_id>/", views.edit_person, name="edit_person"),
    path("meine-angaben/begleitung/hinzufuegen/", views.companion_add, name="companion_add"),
    path("meine-angaben/begleitung/entfernen/", views.companion_remove, name="companion_remove"),
    path("meine-angaben/begleitung/anfrage/", views.companion_change_request, name="companion_change_request"),
    path("meine-freigaben/", views.personal_settings, name="personal_settings"),
    path("freigaben/<str:token>/", views.personal_link, name="personal_link"),
    path("meine-angaben/begleitung/link/", views.send_companion_link, name="send_companion_link"),
]
