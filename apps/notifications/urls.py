from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("", views.notification_list, name="list"),
    path("ler-todas/", views.mark_read, name="read_all"),
    path("<int:pk>/ler/", views.mark_read, name="read"),
]
