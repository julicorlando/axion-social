from django.urls import path

from . import views

app_name = "companies"

urlpatterns = [
    path("trocar/", views.switch_company, name="switch"),
    path("sem-empresa/", views.no_company, name="none"),
    path("suspensa/", views.suspended, name="suspended"),
    path("minha-empresa/", views.my_company, name="mine"),
    path("minha-empresa/excluir/", views.delete_my_company, name="delete_mine"),
    path("identidade-visual/", views.brand, name="brand"),
    path("equipe/", views.team, name="team"),
    path("equipe/<int:pk>/", views.member_edit, name="member_edit"),
    path("equipe/convites/<int:pk>/cancelar/", views.invite_cancel, name="invite_cancel"),
    path("master/", views.master_companies, name="master_list"),
    path("master/nova/", views.master_company_form, name="master_create"),
    path("master/<int:pk>/", views.master_company_form, name="master_edit"),
    path("master/<int:pk>/convidar/", views.master_add_member, name="master_invite"),
    path("master/<int:pk>/excluir/", views.master_company_delete, name="master_delete"),
    path("master/<int:pk>/<str:action>/", views.master_company_status, name="master_status"),
    path("master/usuarios/", views.master_users, name="master_users"),
]
