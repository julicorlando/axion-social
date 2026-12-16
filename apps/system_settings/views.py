import shutil

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.api.models import ApiKey
from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.instagram.models import WebhookEvent
from apps.publications.models import Publication
from apps.social_accounts.models import SocialAccount

from .models import LegalPage


class LegalForm(forms.ModelForm):
    class Meta:
        model = LegalPage
        fields = ["title", "content", "is_draft"]
        widgets = {"content": forms.Textarea(attrs={"rows": 22})}


@login_required
def legal(request, slug=None):
    if not request.user.is_master:
        raise PermissionDenied
    pages = LegalPage.objects.all()
    page = get_object_or_404(LegalPage, slug=slug) if slug else None
    form = LegalForm(request.POST or None, instance=page) if page else None
    if form and request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.updated_by = request.user
        obj.save()
        log_action("master.legal_updated", request=request, obj=obj)
        messages.success(request, "Página atualizada.")
        return redirect("system_settings:legal_edit", slug=slug)
    return render(request, "system_settings/legal.html", {"pages": pages, "page": page, "form": form})


@login_required
def monitoring(request):
    if not request.user.is_master:
        raise PermissionDenied
    redis_ok, queue = False, None
    try:
        import redis

        r = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_timeout=2)
        queue = r.llen("celery")
        redis_ok = True
    except Exception:  # noqa: BLE001
        pass
    disk = shutil.disk_usage(settings.MEDIA_ROOT if settings.MEDIA_ROOT.exists() else "/")
    from django_celery_beat.models import PeriodicTask

    return render(request, "system_settings/monitoring.html", {
        "redis_ok": redis_ok, "queue": queue, "disk": disk,
        "status_counts": Publication.objects.values("status").annotate(n=Count("id")).order_by("status"),
        "failed": Publication.objects.filter(status="FALHOU").select_related("company")[:20],
        "stuck": Publication.objects.filter(status__in=["PROCESSANDO", "AGUARDANDO_RECONCILIACAO"]).select_related("company"),
        "webhooks_pending": WebhookEvent.objects.filter(status="PENDENTE").count(),
        "webhooks_error": WebhookEvent.objects.filter(status="ERRO").count(),
        "accounts_problem": SocialAccount.objects.exclude(status="CONECTADA").select_related("company"),
        "periodic": PeriodicTask.objects.order_by("name"), "now": timezone.now(),
    })


@login_required
def backups(request):
    if not request.user.is_master:
        raise PermissionDenied
    return render(request, "system_settings/backups.html")


@company_required("api.manage")
def api_keys(request):
    new_key = None
    if request.method == "POST":
        name = request.POST.get("name", "").strip()[:100]
        scopes = [s for s in request.POST.getlist("scopes") if s in dict(ApiKey.SCOPES)]
        if name and scopes:
            obj, new_key = ApiKey.generate(request.company, name, scopes, request.user)
            log_action("api.key_created", request=request, obj=obj, data={"name": name, "scopes": scopes})
            messages.success(request, "Chave criada. Copie agora: ela não será exibida novamente.")
        else:
            messages.error(request, "Informe um nome e ao menos um escopo.")
    return render(request, "system_settings/api_keys.html", {
        "keys": ApiKey.objects.filter(company=request.company), "new_key": new_key, "scopes": ApiKey.SCOPES,
        "site_url": settings.SITE_URL,
    })


@company_required("api.manage")
@require_POST
def api_key_revoke(request, pk):
    key = get_object_or_404(ApiKey, pk=pk, company=request.company, revoked_at__isnull=True)
    key.revoked_at = timezone.now()
    key.save(update_fields=["revoked_at"])
    log_action("api.key_revoked", request=request, obj=key)
    messages.success(request, "Chave revogada.")
    return redirect("system_settings:api_keys")
