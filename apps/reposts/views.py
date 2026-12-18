from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.companies.roles import user_can
from apps.inbox.messaging import can_message
from apps.social_accounts.models import SocialAccount

from . import services
from .forms import RepostSettingsForm
from .models import ClientRepost


def _account(request):
    accounts = list(SocialAccount.objects.filter(company=request.company).order_by("pk"))
    wanted = request.GET.get("conta") or request.POST.get("conta")
    acc = next((a for a in accounts if str(a.pk) == str(wanted)), None) or next(
        (a for a in accounts if a.status == SocialAccount.STATUS_CONNECTED), None) or (accounts[0] if accounts else None)
    return accounts, acc


@company_required("inbox.view")
def repost_list(request):
    accounts, account = _account(request)
    cfg = services.settings_for(account) if account else None
    form = None
    if cfg is not None:
        form = RepostSettingsForm(request.POST if request.method == "POST" else None, instance=cfg,
                                  company=request.company)
        if request.method == "POST":
            if not user_can(request, "inbox.reply"):
                raise PermissionDenied
            if form.is_valid():
                form.save()
                log_action("reposts.settings", request=request, obj=cfg)
                messages.success(request, "Configurações de repost salvas.")
                return redirect(f"{reverse('reposts:list')}?conta={account.pk}")
    qs = ClientRepost.objects.filter(company=request.company, social_account=account).select_related(
        "asset", "publication", "conversation") if account else ClientRepost.objects.none()
    status = request.GET.get("status", "abertas")
    if status == "abertas":
        qs = qs.filter(status__in=[ClientRepost.NEW, ClientRepost.REQUESTED, ClientRepost.AUTHORIZED])
    elif status in dict(ClientRepost.STATUS_CHOICES):
        qs = qs.filter(status=status)
    return render(request, "reposts/list.html", {
        "accounts": accounts, "account": account, "form": form, "reposts": qs[:120], "status": status,
        "statuses": ClientRepost.STATUS_CHOICES, "can_message": bool(account and can_message(account)),
        "can_act": user_can(request, "inbox.reply"),
        "month_count": ClientRepost.objects.filter(company=request.company, social_account=account,
                                                   created_at__gte=timezone.now() - timezone.timedelta(days=30)).count()
        if account else 0,
        "created_count": ClientRepost.objects.filter(company=request.company, social_account=account,
                                                     status=ClientRepost.CREATED).count() if account else 0,
    })


@company_required("inbox.reply")
@require_POST
def repost_action(request, pk, op):
    repost = get_object_or_404(ClientRepost, pk=pk, company=request.company)
    back = f"{reverse('reposts:list')}?conta={repost.social_account_id}"
    try:
        if op == "pedir":
            services.request_permission(repost, user=request.user)
            messages.success(request, f"Pedido de autorização enviado para @{repost.handle}.")
        elif op == "autorizar":
            # Autorização obtida fora do direct automático (ex.: a pessoa respondeu por áudio ou WhatsApp).
            repost.status = ClientRepost.AUTHORIZED
            repost.answered_at = timezone.now()
            repost.answer = f"Autorizado manualmente por {request.user.full_name or request.user.email}"[:300]
            repost.save(update_fields=["status", "answered_at", "answer", "updated_at"])
            messages.success(request, "Marcado como autorizado.")
        elif op == "criar":
            if repost.status not in (ClientRepost.AUTHORIZED, ClientRepost.CREATED):
                raise services.RepostError("Só é possível repostar depois da autorização da pessoa.")
            pub = services.create_repost(repost, user=request.user)
            messages.success(request, "Repost montado e enviado para aprovação.")
            log_action("reposts.created", request=request, obj=repost)
            return redirect("publications:detail", uuid=pub.uuid)
        elif op == "baixar":
            services.download_media(repost)
            messages.success(request, "Mídia importada para a biblioteca.")
        elif op == "descartar":
            repost.status = ClientRepost.DISCARDED
            repost.save(update_fields=["status", "updated_at"])
            messages.info(request, "Marcação descartada.")
        else:
            raise Http404
    except services.RepostError as exc:
        repost.error = str(exc)[:500]
        repost.save(update_fields=["error", "updated_at"])
        messages.error(request, str(exc))
    return redirect(back)
