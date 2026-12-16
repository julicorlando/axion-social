from django.urls import path

from . import views

app_name = "campaigns"

urlpatterns = [
    path("", views.campaign_list, name="list"),
    path("nova/", views.campaign_form, name="create"),
    path("ideias/", views.ideas, name="ideas"),
    path("ideias/<int:pk>/", views.idea_toggle, name="idea_toggle"),
    path("<int:pk>/", views.campaign_detail, name="detail"),
    path("<int:pk>/editar/", views.campaign_form, name="edit"),
    path("<int:pk>/excluir/", views.campaign_delete, name="delete"),
]
