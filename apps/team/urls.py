from django.urls import path

from . import views

app_name = "team"

urlpatterns = [
    path("", views.home, name="home"),
    path("ficha/", views.brief, name="brief"),
    path("campanhas/nova/", views.campaign_new, name="campaign_new"),
    path("campanhas/<int:pk>/", views.campaign, name="campaign"),
    path("campanhas/<int:pk>/<slug:op>/", views.campaign_action, name="campaign_action"),
    path("pecas/<int:pk>/<slug:op>/", views.piece_action, name="piece_action"),
    path("comercial/", views.comercial, name="comercial"),
    path("comercial/<int:pk>/sugerir/", views.suggest_reply, name="suggest_reply"),
    path("ti/", views.ti, name="ti"),
]
