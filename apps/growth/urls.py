from django.urls import path

from . import views

app_name = "growth"

urlpatterns = [
    path("melhor-horario/", views.best_time, name="best_time"),
    path("planejamento/", views.plan, name="plan"),
    path("applanner/", views.integration, name="integration"),
    path("link-na-bio/", views.bio, name="bio"),
    path("relatorio-mensal/", views.monthly_report, name="report"),
    path("concorrentes/", views.competitor_list, name="competitors"),
    path("reels/", views.reels_tool, name="reels"),
    path("aprovacao/<uuid:uuid>/link/", views.approval_link_create, name="approval_link"),
]
