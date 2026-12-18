from django.urls import path

from . import views

app_name = "reposts"

urlpatterns = [
    path("", views.repost_list, name="list"),
    path("<int:pk>/<str:op>/", views.repost_action, name="action"),
]
