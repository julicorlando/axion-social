from django.urls import path

from . import views

app_name = "analytics"

urlpatterns = [
    path("", views.report, name="report"),
    path("sincronizar/", views.sync_now, name="sync"),
    path("publico/atualizar/", views.sync_audience_now, name="sync_audience"),
    path("<slug:tab>/", views.report, name="report_tab"),
]
