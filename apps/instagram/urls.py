from django.urls import path

from . import views

app_name = "instagram"

urlpatterns = [
    path("instagram/conectar/", views.connect, name="connect"),
    path("instagram/callback/", views.callback, name="callback"),
    path("facebook/conectar/", views.connect_facebook, name="facebook_connect"),
    path("facebook/conectar-pagina/", views.connect_facebook_page, name="facebook_page_connect"),
    path("facebook/callback/", views.facebook_callback, name="facebook_callback"),
    path("instagram/<int:pk>/sincronizar/", views.sync, name="sync"),
    path("instagram/<int:pk>/desconectar/", views.disconnect, name="disconnect"),
]
