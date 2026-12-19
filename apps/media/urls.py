from django.urls import path

from . import views

app_name = "media"

urlpatterns = [
    path("", views.gallery, name="gallery"),
    path("hochladen/", views.upload, name="upload"),
    path("hochladen/datei/", views.upload_file, name="upload_file"),
    path("downloads/", views.downloads, name="downloads"),
    path("downloads/<int:pk>/", views.package_file, name="package_file"),
    path("<uuid:pk>/", views.item_detail, name="item"),
    path("<uuid:pk>/tag/", views.change_day, name="change_day"),
    path("<uuid:pk>/melden/", views.report, name="report"),
    path("<uuid:pk>/<str:variant>/", views.item_file, name="file"),
]
