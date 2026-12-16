from django.urls import path

from . import views

app_name = "system_settings"

urlpatterns = [
    path("textos-juridicos/", views.legal, name="legal"),
    path("textos-juridicos/<slug:slug>/", views.legal, name="legal_edit"),
    path("monitoramento/", views.monitoring, name="monitoring"),
    path("backups/", views.backups, name="backups"),
    path("api/", views.api_keys, name="api_keys"),
    path("api/<int:pk>/revogar/", views.api_key_revoke, name="api_key_revoke"),
]
