from django.urls import path

from . import studio, views

app_name = "ai"

urlpatterns = [
    path("estudio/", studio.editor, name="studio"),
    path("", views.hub, name="hub"),
    path("legendas/", views.caption_generator, name="caption"),
    path("planejamento-mensal/", views.monthly_plan, name="monthly_plan"),
    path("provedores/", views.providers, name="providers"),
    path("provedores/<int:pk>/excluir/", views.provider_delete, name="provider_delete"),
    path("consumo/", views.usage, name="usage"),
]
