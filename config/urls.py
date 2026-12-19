from django.contrib import admin
from django.urls import include, path

from apps.guests import admin_views

urlpatterns = [
    path("verwaltung/dashboard/", admin_views.dashboard, name="admin_dashboard"),
    path("verwaltung/export/", admin_views.export, name="admin_export"),
    path("verwaltung/", admin.site.urls),
    path("konto/", include("apps.accounts.urls")),
    path("", include("apps.portal.urls")),
]
