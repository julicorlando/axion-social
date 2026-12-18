from django.urls import path

from . import master_views, views

app_name = "links"

urlpatterns = [
    path("criar/", views.signup, name="signup"),
    path("painel/", views.panel, name="panel"),
    path("painel/premium/", views.premium, name="premium"),
    path("painel/premium/retorno/", views.premium_return, name="premium_return"),
    path("mercadopago/webhook/", views.mp_webhook, name="mp_webhook"),
    path("anuncio/<int:pk>/", views.ad_click, name="ad_click"),
    path("anuncio/<int:pk>/imagem/", views.ad_image, name="ad_image"),
    path("master/", master_views.overview, name="master"),
    path("master/paginas/<int:pk>/", master_views.profile_edit, name="master_profile"),
    path("master/assinaturas/<int:pk>/sincronizar/", master_views.sync_subscription, name="master_sync"),
    path("master/anuncios/", master_views.ads, name="master_ads"),
    path("master/anuncios/<int:pk>/", master_views.ads, name="master_ad_edit"),
    path("master/configuracoes/", master_views.settings_view, name="master_settings"),
    path("<str:slug>/", views.public, name="public"),
    path("<str:slug>/ir/<int:pk>/", views.click, name="click"),
    path("<str:slug>/foto/", views.avatar_image, name="avatar_image"),
    path("<str:slug>/imagem/<int:pk>/", views.item_image, name="item_image"),
]
