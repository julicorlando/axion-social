from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.audit.services import log_action

from . import mercadopago as mp
from .forms import AdForm, MasterProfileForm, SettingsForm
from .models import LinkAd, LinkPayment, LinkProfile, LinksSettings, LinkSubscription
from .views import stats_for_master


def master_only(view):
    @wraps(view)
    @login_required
    def wrapper(request, *a, **kw):
        if not request.user.is_master:
            raise PermissionDenied("Área restrita à administração master.")
        return view(request, *a, **kw)

    return wrapper


@master_only
def overview(request):
    q = request.GET.get("q", "").strip()
    plan = request.GET.get("plano", "")
    qs = LinkProfile.objects.select_related("user").order_by("-created_at")
    if q:
        qs = qs.filter(Q(slug__icontains=q) | Q(title__icontains=q) | Q(user__email__icontains=q))
    if plan in (LinkProfile.PLAN_FREE, LinkProfile.PLAN_PREMIUM):
        qs = qs.filter(plan=plan)
    if plan == "suspensas":
        qs = qs.filter(is_suspended=True)
    return render(request, "links/master/overview.html", {
        "page": Paginator(qs, 40).get_page(request.GET.get("page")), "q": q, "plano": plan,
        "stats": stats_for_master(), "cfg": LinksSettings.get(),
        "payments": LinkPayment.objects.select_related("subscription__profile")[:10],
    })


@master_only
def profile_edit(request, pk):
    profile = get_object_or_404(LinkProfile.objects.select_related("user"), pk=pk)
    form = MasterProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_action("links.master_profile", request=request, obj=profile, data=form.cleaned_data | {
            "premium_until": str(form.cleaned_data.get("premium_until") or "")})
        messages.success(request, "Página atualizada.")
        return redirect("links:master")
    return render(request, "links/master/profile.html", {
        "profile": profile, "form": form, "subs": profile.subscriptions.all()[:10],
        "items": profile.items.all()})


@master_only
@require_POST
def sync_subscription(request, pk):
    sub = get_object_or_404(LinkSubscription, pk=pk)
    try:
        mp.sync_preapproval(sub.preapproval_id)
        messages.success(request, "Assinatura sincronizada com o Mercado Pago.")
    except mp.MercadoPagoError as exc:
        messages.error(request, str(exc))
    return redirect("links:master_profile", pk=sub.profile_id)


@master_only
def ads(request, pk=None):
    ad = get_object_or_404(LinkAd, pk=pk) if pk else None
    form = AdForm(request.POST or None, request.FILES or None, instance=ad)
    if request.method == "POST":
        if request.POST.get("delete") and ad:
            ad.delete()
            messages.success(request, "Anúncio excluído.")
            return redirect("links:master_ads")
        if form.is_valid():
            saved = form.save()
            log_action("links.ad_saved", request=request, obj=saved)
            messages.success(request, "Anúncio salvo.")
            return redirect("links:master_ads")
    return render(request, "links/master/ads.html", {"form": form, "ad": ad, "ads": LinkAd.objects.all()})


@master_only
def settings_view(request):
    cfg = LinksSettings.get()
    form = SettingsForm(request.POST or None, instance=cfg)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_action("links.settings", request=request, obj=cfg)
        messages.success(request, "Configurações salvas.")
        return redirect("links:master_settings")
    return render(request, "links/master/settings.html", {
        "form": form, "cfg": cfg,
        "webhook_url": request.build_absolute_uri("/l/mercadopago/webhook/")})
