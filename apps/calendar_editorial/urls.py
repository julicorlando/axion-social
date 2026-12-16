from django.urls import path

from . import views

app_name = "calendar_editorial"

urlpatterns = [
    path("", views.calendar_page, name="calendar"),
    path("eventos/", views.events, name="events"),
]
