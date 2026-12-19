from django.urls import path

from . import webhooks

app_name = "messaging"

urlpatterns = [
    path("brevo/<str:token>/events/", webhooks.brevo_events, name="brevo_events"),
    path("brevo/<str:token>/inbound/", webhooks.brevo_inbound, name="brevo_inbound"),
    path("whatsapp/", webhooks.whatsapp, name="whatsapp"),
]
