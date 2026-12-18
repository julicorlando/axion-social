from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.models import Company, Membership
from apps.companies.roles import ADMIN
from apps.links.models import LinkProfile
from apps.subscriptions.models import LinkPause, SocialPause

from .models import User, UserSession
from .security import is_locked, register_attempt


@never_cache
@login_required
def manage(request):
    return render(request, "accounts/manage.html", {
        "profile": LinkProfile.objects.filter(user=request.user).first(),
        "social": request.user.memberships.exists(),
    })


def _sole_admin(user):
    ids = user.memberships.filter(is_active=True, role=ADMIN).values_list("company_id", flat=True)
    for company in Company.objects.select_for_update().filter(pk__in=ids).order_by("pk"):
        if not Membership.objects.filter(company=company, is_active=True, user__is_active=True, user__social_pause__isnull=True,
                                         role=ADMIN).exclude(user=user).exists():
            return True
    return False


def _clear_sessions(user):
    sessions = UserSession.objects.filter(user=user)
    Session.objects.filter(session_key__in=sessions.values("session_key")).delete()
    sessions.delete()


@sensitive_post_parameters("password")
@login_required
@require_POST
def change(request, product):
    action = request.POST.get("action")
    if product not in ("links", "social") or action not in ("pause", "resume", "delete"):
        raise Http404
    if request.user.is_master and product == "social":
        raise PermissionDenied
    if is_locked(request, request.user.email):
        messages.error(request, "Muitas tentativas. Aguarde antes de tentar novamente.")
        return redirect("accounts:manage")
    try:
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            valid = user.check_password(request.POST.get("password", ""))
            register_attempt(request, user.email, success=valid)
            if not valid:
                messages.error(request, "Senha incorreta.")
                return redirect("accounts:manage")
            profile = LinkProfile.objects.select_for_update().filter(user=user).first()
            if product == "links":
                if not profile:
                    raise Http404
                pauses = LinkPause.objects.filter(profile=profile)
            else:
                pauses = SocialPause.objects.filter(user=user)
            if action == "delete" and request.POST.get("confirm") != "EXCLUIR":
                messages.error(request, "Digite EXCLUIR para confirmar.")
                return redirect("accounts:manage")
            if action != "resume" and product == "social" and _sole_admin(user):
                messages.error(request, "Antes de sair, defina outro administrador ativo para cada empresa que administra.")
                return redirect("accounts:manage")
            if action == "resume":
                pauses.delete()
                messages.success(request, "Acesso reativado.")
            elif action == "pause":
                if product == "links":
                    LinkPause.objects.get_or_create(profile=profile)
                else:
                    SocialPause.objects.get_or_create(user=user)
                messages.success(request, "Conta desativada. Você pode reativá-la nesta página.")
            elif product == "links":
                if profile.subscriptions.exclude(status="cancelled").exists():
                    messages.error(request, "Cancele a assinatura Premium ou a adesão pendente antes de excluir.")
                    return redirect("accounts:manage")
                files = [profile.avatar, *[item.image for item in profile.items.all()]]
                profile.delete()
                for field in files:
                    if field and field.name.startswith("links/"):
                        transaction.on_commit(lambda f=field: f.storage.delete(f.name), robust=True)
                profile = None
            else:
                pauses.delete()
                user.memberships.all().delete()
            log_action(f"account.{product}.{action}", request=request)
            if action == "delete":
                if not profile and not user.memberships.exists() and not user.is_master:
                    _clear_sessions(user)
                    if user.avatar and user.avatar.name.startswith("avatars/"):
                        avatar = user.avatar
                        transaction.on_commit(lambda: avatar.storage.delete(avatar.name), robust=True)
                    user.delete()
                    logout(request)
                    messages.success(request, "Conta excluída.")
                    return redirect("accounts:login")
                messages.success(request, "Conta do serviço excluída. Seu outro acesso foi preservado.")
            if product == "social" and action != "resume":
                _clear_sessions(user)
                logout(request)
                return redirect("accounts:login")
    except ProtectedError:
        messages.error(request, "Há vínculos protegidos. Solicite a revisão do cadastro ao suporte.")
    return redirect("accounts:manage")
