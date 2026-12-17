from django.urls import path

from . import strategy, views

app_name = "growth"

urlpatterns = [
    path("estrategia/", strategy.dashboard, name="strategy"),
    path("estrategia/meta/", strategy.save_goal, name="save_goal"),
    path("oportunidades/", strategy.opportunities, name="opportunities"),
    path("oportunidades/<int:pk>/proposta/", strategy.proposal_pdf, name="proposal_pdf"),
    path("mencoes/", strategy.mentions, name="mentions"),
    path("melhor-horario/", views.best_time, name="best_time"),
    path("planejamento/", views.plan, name="plan"),
    path("applanner/", views.integration, name="integration"),
    path("link-na-bio/", views.bio, name="bio"),
    path("relatorio-mensal/", views.monthly_report, name="report"),
    path("concorrentes/", views.competitor_list, name="competitors"),
    path("reels/", views.reels_tool, name="reels"),
    path("analise-de-perfil/", views.audit_list, name="audits"),
    path("analise-de-perfil/<int:pk>/", views.audit_detail, name="audit_detail"),
    path("aprovacao/<uuid:uuid>/link/", views.approval_link_create, name="approval_link"),
]
