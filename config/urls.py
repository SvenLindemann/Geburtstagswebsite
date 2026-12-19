from django.contrib import admin
from django.db import connection
from django.http import HttpResponse
from django.urls import include, path

from apps.guests import admin_views
from apps.messaging import admin_views as messaging_admin



def healthz(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


urlpatterns = [
    path("healthz", healthz),
    path("verwaltung/dashboard/", admin_views.dashboard, name="admin_dashboard"),
    path("verwaltung/export/", admin_views.export, name="admin_export"),
    path("verwaltung/nachricht/neu/", messaging_admin.compose, name="admin_compose"),
    path("verwaltung/", admin.site.urls),
    path("konto/", include("apps.accounts.urls")),
    path("unterkunft/", include("apps.lodging.urls")),
    path("fotos/", include("apps.media.urls")),
    path("hooks/", include("apps.messaging.urls")),
    path("", include("apps.portal.urls")),
]
