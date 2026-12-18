import json
import logging
import random

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_safe

from apps.accounts.views import _finish_login, send_email_confirmation
from apps.audit.services import log_action

from . import mercadopago as mp
from .forms import ClaimForm, LinkItemForm, ProfileForm, SignupForm
from .models import LinkAd, LinkClick, LinkItem, LinkProfile, LinksSettings, LinkSubscription

logger = logging.getLogger(__name__)


def _ip(request):
    return (request.META.get("HTTP_X_FORWARDED_FOR") or request.META.get("REMOTE_ADDR") or "").split(",")[0].strip()


# ------------------------------------------------------------------ cadastro

def signup(request):
    cfg = LinksSettings.get()
    if request.user.is_authenticated:
        if hasattr(request.user, "link_profile"):
            return redirect("links:panel")
        return claim(request)
    if not cfg.signup_open:
        return render(request, "links/closed.html", status=403)
    form = SignupForm(request.POST or None, initial={"slug": request.GET.get("endereco", "")})
    if request.method == "POST":
        key = f"links-signup:{_ip(request)}"
        if cache.get(key, 0) >= 5:
            messages.error(request, "Muitos cadastros a partir desta rede. Tente novamente em 1 hora.")
            return render(request, "links/signup.html", {"form": form, "cfg": cfg})
        if form.is_valid():
            d = form.cleaned_data
            with transaction.atomic():
                user = get_user_model().objects.create_user(email=d["email"], password=d["password"],
                                                            full_name=d["full_name"])
                profile = LinkProfile.objects.create(user=user, slug=d["slug"], title=d["full_name"][:60])
            cache.set(key, cache.get(key, 0) + 1, 3600)
            send_email_confirmation(user)
            _finish_login(request, user, remember=True)
            log_action("links.signup", request=request, user=user, obj=profile)
            messages.success(request, "Sua página foi criada! Adicione seus links e compartilhe na bio.")
            return redirect("links:panel")
    return render(request, "links/signup.html", {"form": form, "cfg": cfg})


@login_required
def claim(request):
    if hasattr(request.user, "link_profile"):
        return redirect("links:panel")
    form = ClaimForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        LinkProfile.objects.create(user=request.user, slug=form.cleaned_data["slug"],
                                   title=(request.user.full_name or form.cleaned_data["slug"])[:60])
        messages.success(request, "Sua página foi criada!")
        return redirect("links:panel")
    return render(request, "links/claim.html", {"form": form})


# ------------------------------------------------------------------ painel do usuário

def _profile(request):
    profile = getattr(request.user, "link_profile", None)
    if profile is None:
        raise Http404
    return profile


@login_required
def panel(request):
    if not hasattr(request.user, "link_profile"):
        return redirect("links:signup")
    profile = request.user.link_profile
    profile_form = ProfileForm(request.POST if request.POST.get("form") == "perfil" else None,
                               request.FILES if request.POST.get("form") == "perfil" else None, instance=profile)
    item_form = LinkItemForm(request.POST if request.POST.get("form") == "link" else None,
                             request.FILES if request.POST.get("form") == "link" else None)
    if request.method == "POST":
        action = request.POST.get("form")
        if action == "perfil" and profile_form.is_valid():
            profile_form.save()
            messages.success(request, "Página atualizada.")
            return redirect("links:panel")
        if action == "link" and item_form.is_valid():
            item = item_form.save(commit=False)
            item.profile = profile
            item.position = profile.items.count()
            item.save()
            messages.success(request, "Link adicionado.")
            return redirect("links:panel")
        if pk := request.POST.get("delete"):
            LinkItem.objects.filter(profile=profile, pk=pk).delete()
            return redirect("links:panel")
        if pk := request.POST.get("toggle"):
            item = get_object_or_404(LinkItem, profile=profile, pk=pk)
            item.active = not item.active
            item.save(update_fields=["active"])
            return redirect("links:panel")
        if (pk := request.POST.get("move")) and (direction := request.POST.get("dir")):
            items = list(profile.items.all())
            idx = next((i for i, x in enumerate(items) if str(x.pk) == pk), None)
            j = idx + (-1 if direction == "up" else 1) if idx is not None else None
            if j is not None and 0 <= j < len(items):
                items[idx], items[j] = items[j], items[idx]
                for pos, x in enumerate(items):
                    LinkItem.objects.filter(pk=x.pk).update(position=pos)
            return redirect("links:panel")
    since = timezone.now() - timezone.timedelta(days=30)
    return render(request, "links/panel.html", {
        "profile": profile, "profile_form": profile_form, "item_form": item_form, "items": profile.items.all(),
        "clicks_30": LinkClick.objects.filter(item__profile=profile, created_at__gte=since).count(),
        "public_url": request.build_absolute_uri(reverse("links:public", args=[profile.slug])),
        "cfg": LinksSettings.get(),
    })


@login_required
def premium(request):
    profile = _profile(request)
    cfg = LinksSettings.get()
    sub = (profile.subscriptions.filter(status="authorized").first()
           or profile.subscriptions.filter(status__in=("paused", "pending")).first()
           or profile.subscriptions.first())
    if request.method == "POST":
        op = request.POST.get("op")
        try:
            if op == "assinar":
                if profile.pixcharge_set.filter(paid=False, expires__gt=timezone.now(), payment_id__isnull=False).exists():
                    messages.info(request, "Existe um Pix aberto. Consulte o Pix ou aguarde o vencimento antes de assinar.")
                    return redirect("links:premium")
                if profile.is_premium and sub and sub.status == "authorized":
                    messages.info(request, "Seu Premium já está ativo.")
                    return redirect("links:premium")
                checkout = mp.create_checkout(profile)
                log_action("links.checkout", request=request, obj=profile)
                return redirect(checkout.init_point)
            if op == "cancelar" and sub and sub.status in ("authorized", "paused", "pending"):
                mp.cancel(sub)
                messages.info(request, "Assinatura cancelada. O Premium continua até o fim do período pago.")
                log_action("links.cancel", request=request, obj=profile)
                return redirect("links:premium")
        except mp.MercadoPagoError as exc:
            messages.error(request, str(exc))
        return redirect("links:premium")
    return render(request, "links/premium.html", {"profile": profile, "cfg": cfg, "sub": sub})


@login_required
def premium_return(request):
    profile = _profile(request)
    pid = request.GET.get("preapproval_id", "")
    if pid and profile.subscriptions.filter(preapproval_id=pid).exists():
        try:
            mp.sync_preapproval(pid)
        except mp.MercadoPagoError:
            logger.warning("Falha ao sincronizar assinatura %s no retorno", pid, exc_info=True)
    profile.refresh_from_db()
    if profile.is_premium:
        messages.success(request, "Premium ativo! Os anúncios já saíram da sua página. 🎉")
    else:
        messages.info(request, "Recebemos seu retorno do Mercado Pago. Assim que o pagamento for aprovado, "
                               "o Premium é ativado automaticamente.")
    return redirect("links:premium")


# ------------------------------------------------------------------ página pública

def _eligible_ads():
    now = timezone.now()
    return (LinkAd.objects.filter(active=True)
            .filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now))
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now)))


def _pick_ads(cfg):
    if not cfg.ads_enabled:
        return {}
    ads = list(_eligible_ads())
    chosen = {}
    for place in (LinkAd.PLACE_TOP, LinkAd.PLACE_BETWEEN, LinkAd.PLACE_FOOTER):
        pool = [a for a in ads if a.placement == place]
        if pool:
            chosen[place] = random.choices(pool, weights=[max(a.weight, 1) for a in pool])[0]
    return chosen


def public(request, slug):
    profile = get_object_or_404(LinkProfile.objects.select_related("user"), slug=slug.lower())
    if profile.is_suspended or hasattr(profile, "link_pause") or not profile.user.is_active:
        return render(request, "links/unavailable.html", status=404)
    preview = request.GET.get("previa") == "1"
    if not preview:
        LinkProfile.objects.filter(pk=profile.pk).update(views=F("views") + 1)
    cfg = LinksSettings.get()
    items = list(profile.items.filter(active=True))
    ads = _pick_ads(cfg) if profile.show_ads else {}
    if ads and not preview:
        LinkAd.objects.filter(pk__in=[a.pk for a in ads.values()]).update(impressions=F("impressions") + 1)
    blocks, between = [], ads.get(LinkAd.PLACE_BETWEEN)
    every = max(cfg.ad_every, 1)
    for i, item in enumerate(items, start=1):
        blocks.append(("link", item))
        if between and i % every == 0 and i < len(items):
            blocks.append(("ad", between))
    if between and items and len(items) < every:
        blocks.append(("ad", between))
    resp = render(request, "links/public.html", {
        "profile": profile, "theme": profile.theme_data, "blocks": blocks, "top_ad": ads.get(LinkAd.PLACE_TOP),
        "footer_ad": ads.get(LinkAd.PLACE_FOOTER), "show_badge": profile.show_ads and cfg.show_badge,
    })
    resp["X-Robots-Tag"] = "index, follow"
    return resp


def _link_image(field):
    """Serve somente a imagem referenciada no registro de uma página de links."""
    if not field or not field.name.startswith("links/"):
        raise Http404
    extension = field.name.rsplit(".", 1)[-1].lower()
    content_type = {"gif": "image/gif", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}.get(extension)
    if content_type is None:
        raise Http404
    try:
        response = FileResponse(field.open("rb"), content_type=content_type)
    except OSError as exc:
        raise Http404 from exc
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_safe
def ad_image(request, pk):
    # O master pode conferir inclusive anúncios pausados. Visitantes só veem campanhas vigentes.
    if request.user.is_authenticated and request.user.is_master:
        ad = get_object_or_404(LinkAd, pk=pk)
    else:
        if not LinksSettings.get().ads_enabled:
            raise Http404
        ad = get_object_or_404(_eligible_ads(), pk=pk)
    return _link_image(ad.image)


def _public_profile(slug):
    return get_object_or_404(LinkProfile, slug=slug.lower(), is_suspended=False, link_pause__isnull=True, user__is_active=True)


@require_safe
def avatar_image(request, slug):
    profile = _public_profile(slug)
    return _link_image(profile.avatar)


@require_safe
def item_image(request, slug, pk):
    profile = _public_profile(slug)
    items = profile.items.all()
    if not (request.user.is_authenticated and request.user.pk == profile.user_id):
        items = items.filter(active=True)
    item = get_object_or_404(items, pk=pk)
    return _link_image(item.image)


def click(request, slug, pk):
    item = get_object_or_404(LinkItem, pk=pk, profile__slug=slug.lower(), profile__is_suspended=False,
                             profile__link_pause__isnull=True, profile__user__is_active=True, active=True)
    LinkItem.objects.filter(pk=item.pk).update(clicks=F("clicks") + 1)
    LinkClick.objects.create(item=item, referrer=(request.META.get("HTTP_REFERER") or "")[:60])
    return redirect(item.url)


def ad_click(request, pk):
    ad = get_object_or_404(LinkAd, pk=pk)
    LinkAd.objects.filter(pk=ad.pk).update(clicks=F("clicks") + 1)
    return redirect(ad.url)


# ------------------------------------------------------------------ webhook Mercado Pago

@csrf_exempt
def mp_webhook(request):
    if request.method != "POST":
        return HttpResponse(status=405)
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return HttpResponseBadRequest()
    if request.GET.get("type") == "payment":
        from apps.subscriptions.billing import hook

        return hook(request)
    kind = body.get("type") or body.get("topic") or request.GET.get("type") or request.GET.get("topic") or ""
    data_id = str((body.get("data") or {}).get("id") or request.GET.get("data.id") or request.GET.get("id") or "")
    if not data_id:
        return HttpResponse(status=200)
    if not mp.valid_signature(request, data_id):
        logger.warning("Webhook do Mercado Pago com assinatura inválida (%s %s)", kind, data_id)
        return HttpResponse(status=401)
    try:
        if kind in ("subscription_preapproval", "preapproval"):
            mp.sync_preapproval(data_id)
        elif kind in ("subscription_authorized_payment", "authorized_payment"):
            mp.sync_authorized_payment(data_id)
    except mp.MercadoPagoError:
        logger.warning("Falha ao processar webhook do Mercado Pago %s %s", kind, data_id, exc_info=True)
        return HttpResponse(status=502)  # o Mercado Pago tenta de novo
    return HttpResponse(status=200)


def stats_for_master():
    subs = LinkSubscription.objects.filter(status="authorized")
    return {"profiles": LinkProfile.objects.count(),
            "premium": LinkProfile.objects.filter(plan=LinkProfile.PLAN_PREMIUM, premium_until__gt=timezone.now()).count()
            + LinkProfile.objects.filter(plan=LinkProfile.PLAN_PREMIUM, premium_until__isnull=True).count(),
            "mrr": subs.aggregate(s=Sum("amount"))["s"] or 0,
            "views": LinkProfile.objects.aggregate(s=Sum("views"))["s"] or 0,
            "ad_impressions": LinkAd.objects.aggregate(s=Sum("impressions"))["s"] or 0,
            "ad_clicks": LinkAd.objects.aggregate(s=Sum("clicks"))["s"] or 0}
