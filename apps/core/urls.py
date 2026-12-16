from django.urls import path

from apps.dashboard.views import root

from . import views

app_name = "core"

urlpatterns = [
    path("", views.landing, name="landing"),
    path("inicio/", root, name="root"),
    path("health/", views.health, name="health"),
    path("privacidade/", views.legal_page, {"slug": "privacidade"}, name="privacy"),
    path("termos/", views.legal_page, {"slug": "termos"}, name="terms"),
    path("exclusao-de-dados/", views.legal_page, {"slug": "exclusao-de-dados"}, name="data_deletion"),
]
