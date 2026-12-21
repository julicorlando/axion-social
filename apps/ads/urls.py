from django.urls import path

from . import views

app_name = "ads"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("contas/", views.accounts, name="accounts"),
    path("contas/<int:pk>/", views.account_edit, name="account_edit"),
    path("conectar/", views.connect, name="connect"),
    path("desconectar/", views.disconnect_view, name="disconnect"),
    path("sincronizar/", views.sync_now, name="sync"),
    path("campanhas/<int:pk>/status/", views.campaign_status, name="campaign_status"),
    path("campanhas/<int:pk>/orcamento/", views.campaign_budget, name="campaign_budget"),
    path("impulsionar/", views.boost_pick, name="boost_pick"),
    path("impulsionar/<str:media_id>/", views.boost, name="boost"),
    path("cidades/", views.cities, name="cities"),
]
