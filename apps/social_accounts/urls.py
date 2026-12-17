from django.urls import path

from . import views

app_name = "social_accounts"

urlpatterns = [
    path("redes-sociais/", views.account_list, name="list"),
    path("redes-sociais/<int:pk>/remover/", views.remove, name="remove"),
]
