from django.urls import path

from . import views

app_name = "media_library"

urlpatterns = [
    path("", views.library, name="list"),
    path("enviar/", views.upload, name="upload"),
    path("importar-link/", views.import_url, name="import_url"),
    path("pastas/nova/", views.folder_create, name="folder_create"),
    path("<uuid:uuid>/", views.detail, name="detail"),
    path("<uuid:uuid>/arquivo/<str:variant>/", views.serve_file, name="file"),
    path("<uuid:uuid>/<str:op>/", views.action, name="action"),
    path("publico/<str:token>/", views.signed_file, name="signed"),
]
