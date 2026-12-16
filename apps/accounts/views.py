import base64
import io
import time

import pyotp
import qrcode
import qrcode.image.svg
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.sessions.models import Session
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.middleware import SESSION_KEY
from apps.companies.models import Invitation, Membership
from apps.core.utils import client_ip, sha256, user_agent

from .forms import AcceptInvitationForm, LoginForm, ProfileForm, TOTPForm
from .models import LoginHistory, User, UserSession
from .security import is_locked, register_attempt

PENDING_2FA = "_pending_2fa"
EMAIL_CONFIRM_SALT = "axion.email-confirm"


def _history(request, user, event):
    LoginHistory.objects.create(user=user, event=event, ip_address=client_ip(request),
                                user_agent=user_agent(request))


def _finish_login(request, user, remember=False):
    login(request, user, backend="apps.accounts.backends.EmailBackend")
    if not remember:
        request.session.set_expiry(0)
    request.session.pop(PENDING_2FA, None)
    request.session.save()
    UserSession.objects.update_or_create(
        session_key=request.session.session_key,
        defaults={"user": user, "ip_address": client_ip(request), "user_agent": user_agent(request)},
    )
    request.session["_tracked"] = True
    _history(request, user, "login")
    log_action("auth.login", request=request, user=user, description="Login realizado")


def _safe_next(request, default="dashboard:home"):
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return nxt
    return reverse(default)


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].lower()
        existing = User.objects.filter(email__iexact=email).first()
        if is_locked(request, email):
            if existing:
                _history(request, existing, "locked")
            messages.error(request, f"Muitas tentativas. Tente novamente em {settings.LOGIN_LOCKOUT_MINUTES} minutos.")
            return render(request, "accounts/login.html", {"form": form}, status=429)
        from django.contrib.auth import authenticate

        user = authenticate(request, email=email, password=form.cleaned_data["password"])
        register_attempt(request, email, success=user is not None)
        if user is None:
            if existing:
                _history(request, existing, "failed")
            messages.error(request, "E-mail ou senha inválidos.")
        elif user.totp_enabled:
            request.session[PENDING_2FA] = {"uid": user.pk, "ts": time.time(),
                                            "remember": form.cleaned_data["remember"],
                                            "next": _safe_next(request)}
            return redirect("accounts:login_2fa")
        else:
            _finish_login(request, user, form.cleaned_data["remember"])
            return redirect(_safe_next(request))
    return render(request, "accounts/login.html", {"form": form, "next": request.GET.get("next", "")})


def login_2fa_view(request):
    pending = request.session.get(PENDING_2FA)
    if not pending or time.time() - pending["ts"] > 300:
        request.session.pop(PENDING_2FA, None)
        messages.warning(request, "Sessão de verificação expirada. Faça login novamente.")
        return redirect("accounts:login")
    user = get_object_or_404(User, pk=pending["uid"], is_active=True)
    form = TOTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if is_locked(request, user.email):
            messages.error(request, "Muitas tentativas. Aguarde alguns minutos.")
            return redirect("accounts:login")
        totp = pyotp.TOTP(user.totp_secret)
        if totp.verify(form.cleaned_data["code"], valid_window=1):
            register_attempt(request, user.email, True)
            nxt = pending.get("next") or reverse("dashboard:home")
            _finish_login(request, user, pending.get("remember", False))
            return redirect(nxt)
        register_attempt(request, user.email, False)
        _history(request, user, "2fa_failed")
        messages.error(request, "Código inválido.")
    return render(request, "accounts/login_2fa.html", {"form": form})


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        _history(request, request.user, "logout")
        UserSession.objects.filter(session_key=request.session.session_key).delete()
    logout(request)
    messages.success(request, "Você saiu da plataforma.")
    return redirect("accounts:login")


@login_required
def account_view(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Dados atualizados.")
        return redirect("accounts:account")
    return render(request, "accounts/account.html", {"form": form})


@login_required
def password_change_view(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        # encerra as demais sessões
        others = UserSession.objects.filter(user=user).exclude(session_key=request.session.session_key)
        Session.objects.filter(session_key__in=others.values_list("session_key", flat=True)).delete()
        others.delete()
        log_action("auth.password_changed", request=request)
        messages.success(request, "Senha alterada. As outras sessões foram encerradas.")
        return redirect("accounts:security")
    return render(request, "accounts/password_change.html", {"form": form})


@login_required
def security_view(request):
    sessions = UserSession.objects.filter(user=request.user)
    history = LoginHistory.objects.filter(user=request.user)[:30]
    return render(request, "accounts/security.html", {
        "sessions": sessions, "history": history, "current_key": request.session.session_key,
    })


@login_required
@require_POST
def revoke_session_view(request, pk):
    sess = get_object_or_404(UserSession, pk=pk, user=request.user)
    Session.objects.filter(session_key=sess.session_key).delete()
    is_current = sess.session_key == request.session.session_key
    sess.delete()
    log_action("auth.session_revoked", request=request, description=f"Sessão {sess.device} encerrada")
    if is_current:
        logout(request)
        return redirect("accounts:login")
    messages.success(request, "Sessão encerrada.")
    return redirect("accounts:security")


@login_required
@require_POST
def revoke_all_sessions_view(request):
    others = UserSession.objects.filter(user=request.user).exclude(session_key=request.session.session_key)
    Session.objects.filter(session_key__in=list(others.values_list("session_key", flat=True))).delete()
    count = others.count()
    others.delete()
    messages.success(request, f"{count} sessão(ões) encerrada(s).")
    return redirect("accounts:security")


def _qr_svg(uri):
    img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=8)
    buf = io.BytesIO()
    img.save(buf)
    return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()


@login_required
def two_factor_setup_view(request):
    user = request.user
    if user.totp_enabled:
        return redirect("accounts:security")
    secret = request.session.get("_totp_setup") or pyotp.random_base32()
    request.session["_totp_setup"] = secret
    totp = pyotp.TOTP(secret)
    uri = totp.provisioning_uri(name=user.email, issuer_name="Axion Social")
    form = TOTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if totp.verify(form.cleaned_data["code"], valid_window=1):
            user.totp_secret = secret
            user.totp_enabled = True
            user.save(update_fields=["totp_secret", "totp_enabled"])
            request.session.pop("_totp_setup", None)
            log_action("auth.2fa_enabled", request=request)
            messages.success(request, "Autenticação em dois fatores ativada.")
            return redirect("accounts:security")
        messages.error(request, "Código inválido. Confira o horário do celular e tente novamente.")
    return render(request, "accounts/two_factor_setup.html", {"form": form, "qr": _qr_svg(uri), "secret": secret})


@login_required
@require_POST
def two_factor_disable_view(request):
    if not request.user.check_password(request.POST.get("password", "")):
        messages.error(request, "Senha incorreta.")
        return redirect("accounts:security")
    request.user.totp_enabled = False
    request.user.totp_secret = ""
    request.user.save(update_fields=["totp_enabled", "totp_secret"])
    log_action("auth.2fa_disabled", request=request)
    messages.success(request, "Autenticação em dois fatores desativada.")
    return redirect("accounts:security")


# Confirmação de e-mail ------------------------------------------------------

def send_email_confirmation(user):
    token = signing.dumps({"uid": user.pk, "email": user.email}, salt=EMAIL_CONFIRM_SALT)
    link = settings.SITE_URL + reverse("accounts:confirm_email", args=[token])
    send_mail("Confirme seu e-mail — Axion Social",
              f"Olá, {user.first_name}!\n\nConfirme seu e-mail acessando o link abaixo:\n{link}\n\n"
              "O link é válido por 3 dias.", settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=True)


def confirm_email_view(request, token):
    try:
        data = signing.loads(token, salt=EMAIL_CONFIRM_SALT, max_age=60 * 60 * 24 * 3)
    except signing.BadSignature:
        messages.error(request, "Link de confirmação inválido ou expirado.")
        return redirect("accounts:login")
    User.objects.filter(pk=data["uid"], email=data["email"]).update(email_verified=True)
    messages.success(request, "E-mail confirmado com sucesso.")
    return redirect("accounts:login")


@login_required
@require_POST
def resend_confirmation_view(request):
    if not request.user.email_verified:
        send_email_confirmation(request.user)
        messages.success(request, "Enviamos um novo link de confirmação.")
    return redirect("accounts:account")


# Convites ------------------------------------------------------------------

def accept_invitation_view(request, token):
    inv = Invitation.objects.filter(token_hash=sha256(token)).select_related("company").first()
    if inv is None or not inv.is_valid:
        return render(request, "accounts/invitation_invalid.html", status=410)
    existing = User.objects.filter(email__iexact=inv.email).first()

    if existing:
        if not request.user.is_authenticated or request.user.pk != existing.pk:
            messages.info(request, f"Entre com a conta {inv.email} para aceitar o convite.")
            return redirect(f"{reverse('accounts:login')}?next={request.path}")
        if request.method == "POST":
            with transaction.atomic():
                Membership.objects.update_or_create(user=existing, company=inv.company,
                                                    defaults={"role": inv.role, "is_active": True})
                inv.accepted_at = timezone.now()
                inv.save(update_fields=["accepted_at"])
            request.session[SESSION_KEY] = inv.company_id
            messages.success(request, f"Você agora faz parte de {inv.company}.")
            return redirect("dashboard:home")
        return render(request, "accounts/invitation_accept.html", {"inv": inv, "existing": True})

    form = AcceptInvitationForm(request.POST or None, email=inv.email)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = User.objects.create_user(email=inv.email, password=form.cleaned_data["password1"],
                                            full_name=form.cleaned_data["full_name"], email_verified=True)
            Membership.objects.create(user=user, company=inv.company, role=inv.role)
            inv.accepted_at = timezone.now()
            inv.save(update_fields=["accepted_at"])
        log_action("team.invitation_accepted", user=user, company=inv.company, obj=inv)
        _finish_login(request, user)
        request.session[SESSION_KEY] = inv.company_id
        messages.success(request, f"Bem-vindo(a) ao Axion Social, {user.first_name}!")
        return redirect("dashboard:home")
    return render(request, "accounts/invitation_accept.html", {"inv": inv, "form": form, "existing": False})
