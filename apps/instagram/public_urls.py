from django.urls import path

from . import views

urlpatterns = [
    path("webhooks/meta/", views.webhook, name="meta_webhook"),
    path("meta/data-deletion/", views.data_deletion_callback, name="meta_data_deletion"),
    path("meta/deauthorize/", views.deauthorize_callback, name="meta_deauthorize"),
    path("exclusao-de-dados/status/<str:code>/", views.deletion_status, name="meta_deletion_status"),
]
