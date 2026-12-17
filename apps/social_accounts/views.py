from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from apps.audit.services import log_action
from apps.companies.roles import user_can
from apps.publications.models import PublicationStatus

from apps.companies.mixins import company_required
from apps.instagram.oauth import facebook_redirect_uri, instagram_redirect_uri

from .models import SocialAccount


@company_required("publication.view")
def account_list(request):
    accounts = SocialAccount.objects.filter(company=request.company)
    return render(request, "social_accounts/list.html", {
        "accounts": accounts,
        "can_remove": user_can(request, "social.connect"),
        "instagram_configured": bool((settings.INSTAGRAM_APP_ID and settings.INSTAGRAM_APP_SECRET)
                                     or (settings.FACEBOOK_APP_ID and settings.FACEBOOK_APP_SECRET)),
        "facebook_configured": bool(settings.INSTAGRAM_APP_ID and settings.FACEBOOK_APP_ID and settings.FACEBOOK_APP_SECRET),
        "page_login_configured": bool(settings.FACEBOOK_APP_ID and settings.FACEBOOK_LOGIN_PAGE_CONFIG_ID),
        "ig_redirect": instagram_redirect_uri(), "fb_redirect": facebook_redirect_uri(),
    })


@company_required("social.connect")
@require_http_methods(["GET", "POST"])
@transaction.atomic
def remove(request, pk):
    accounts = SocialAccount.objects.filter(company=request.company)
    if request.method == "POST":
        accounts = accounts.select_for_update()
    account = get_object_or_404(accounts, pk=pk)
    handle = "@" + account.username.lstrip("@")
    posts = account.publications.filter(company=request.company)
    context = {"account": account, "handle": handle, "post_count": posts.count()}
    if request.method == "GET":
        return render(request, "social_accounts/remove.html", context)

    if not account.username or request.POST.get("handle", "").strip() != handle:
        context["error"] = "Digite o perfil exatamente como aparece acima."
        return render(request, "social_accounts/remove.html", context, status=400)

    # Trave também os agendamentos para não disputar o envio com o worker.
    states = set(posts.select_for_update().values_list("status", flat=True))
    if states & {PublicationStatus.PROCESSANDO, PublicationStatus.AGUARDANDO_RECONCILIACAO}:
        context["error"] = "Há uma publicação em processamento ou reconciliação. Aguarde e tente novamente."
        return render(request, "social_accounts/remove.html", context, status=409)

    # Estas duas relações usam SET_NULL. As conversas, comentários e métricas
    # pertencem à conexão e são excluídos por CASCADE.
    posts.delete()
    account.webhook_events.filter(company=request.company).delete()
    account.webhook_events.filter(company__isnull=True).delete()
    log_action("social.removed", request=request, obj=account)
    account.delete()
    messages.success(request, f"{handle} e os dados vinculados foram removidos do Axion Social.")
    return redirect("social_accounts:list")
