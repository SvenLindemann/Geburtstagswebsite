from django.urls import path

from . import views

app_name = "lodging"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("<int:booking_id>/zusatznaechte/", views.request_extension, name="request_extension"),
    path("anfrage/<int:request_id>/zurueckziehen/", views.withdraw_extension, name="withdraw_extension"),
    path("zustimmung/<int:consent_id>/", views.consent_logged_in, name="consent_logged_in"),
    path("zustimmen/<str:token>/", views.consent_link, name="consent"),
    path("<int:booking_id>/zahlung-gemeldet/", views.report_payment, name="report_payment"),
]
