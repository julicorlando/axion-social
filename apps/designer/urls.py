from django.urls import path

from . import views

app_name = "designer"

urlpatterns = [
    path("", views.project_list, name="list"),
    path("novo/", views.editor, name="new"),
    path("logo/", views.company_logo, name="logo"),
    path("<int:pk>/", views.editor, name="edit"),
    path("<int:pk>/salvar/", views.save, name="save"),
    path("<int:pk>/exportar/", views.export, name="export"),
    path("<int:pk>/<str:op>/", views.project_action, name="action"),
]
