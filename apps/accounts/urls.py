from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import lifecycle, views

app_name = "accounts"

urlpatterns = [
    path("conta/gerenciar/", lifecycle.manage, name="manage"),
    path("conta/gerenciar/<slug:product>/", lifecycle.change, name="change_access"),
    path("login/", views.login_view, name="login"),
    path("login/verificacao/", views.login_2fa_view, name="login_2fa"),
    path("sair/", views.logout_view, name="logout"),
    path("minha-conta/", views.account_view, name="account"),
    path("minha-conta/seguranca/", views.security_view, name="security"),
    path("minha-conta/senha/", views.password_change_view, name="password_change"),
    path("minha-conta/sessoes/<int:pk>/encerrar/", views.revoke_session_view, name="revoke_session"),
    path("minha-conta/sessoes/encerrar-todas/", views.revoke_all_sessions_view, name="revoke_all_sessions"),
    path("minha-conta/2fa/ativar/", views.two_factor_setup_view, name="2fa_setup"),
    path("minha-conta/2fa/desativar/", views.two_factor_disable_view, name="2fa_disable"),
    path("minha-conta/confirmar-email/reenviar/", views.resend_confirmation_view, name="resend_confirmation"),
    path("confirmar-email/<str:token>/", views.confirm_email_view, name="confirm_email"),
    path("convite/<str:token>/", views.accept_invitation_view, name="accept_invitation"),
    path("recuperar-senha/", auth_views.PasswordResetView.as_view(
        template_name="accounts/password_reset.html",
        email_template_name="accounts/email/password_reset.txt",
        subject_template_name="accounts/email/password_reset_subject.txt",
        success_url=reverse_lazy("accounts:password_reset_done")), name="password_reset"),
    path("recuperar-senha/enviado/", auth_views.PasswordResetDoneView.as_view(
        template_name="accounts/password_reset_done.html"), name="password_reset_done"),
    path("recuperar-senha/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="accounts/password_reset_confirm.html",
        success_url=reverse_lazy("accounts:password_reset_complete")), name="password_reset_confirm"),
    path("recuperar-senha/concluido/", auth_views.PasswordResetCompleteView.as_view(
        template_name="accounts/password_reset_complete.html"), name="password_reset_complete"),
]
