from django.urls import path

from . import views

app_name = "publications"

urlpatterns = [
    path("", views.publication_list, name="list"),
    path("nova/", views.publication_create, name="create"),
    path("aprovacoes/", views.approvals, name="approvals"),
    path("aprovacoes/lote/", views.approvals_bulk, name="approvals_bulk"),
    path("<uuid:uuid>/", views.publication_detail, name="detail"),
    path("<uuid:uuid>/editar/", views.publication_edit, name="edit"),
    path("<uuid:uuid>/reagendar/", views.reschedule_json, name="reschedule"),
    path("<uuid:uuid>/<str:op>/", views.publication_action, name="action"),
]
