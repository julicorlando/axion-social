from django.urls import path

from apps.dashboard.views import root

from . import sales, views

app_name = "core"

urlpatterns = [
    path("", sales.index, name="landing"),
    path("avaliacao/", sales.index, name="evaluation"),
    path("master/interessados/", sales.leads, name="leads"),
    path("inicio/", root, name="root"),
    path("health/", views.health, name="health"),
    path("privacidade/", views.legal_page, {"slug": "privacidade"}, name="privacy"),
    path("termos/", views.legal_page, {"slug": "termos"}, name="terms"),
    path("exclusao-de-dados/", views.legal_page, {"slug": "exclusao-de-dados"}, name="data_deletion"),
]
