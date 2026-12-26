import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.analytics import selectors as an_selectors
from apps.analytics.models import MediaInsight
from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.companies.roles import user_can
from apps.instagram import oauth
from apps.instagram.client import MetaAPIError, MetaTimeoutError
from apps.publications.models import Publication

from . import services
from .forms import AdAccountForm, BoostForm
from .models import AdAccount, AdCampaign

logger = logging.getLogger(__name__)


def _selected_account(request):
    aid = request.GET.get("conta_anuncio")
    qs = AdAccount.objects.filter(company=request.company, is_active=True)
    return qs.filter(pk=aid).first() if aid and aid.isdigit() else None


@company_required("ads.view")
def dashboard(request):
    company = request.company
    key, start, end = an_selectors.resolve_period(request, company.timezone)
    ad_account = _selected_account(request)
    conn = services.connection(company)
    ctx = {
        "conn": conn, "period_key": key, "periods": an_selectors.PERIODS, "start": start, "end": end,
        "ad_accounts": AdAccount.objects.filter(company=company, is_active=True), "ad_account": ad_account,
        "summary": services.summary(company, start, end, ad_account),
        "ad_campaigns": services.campaigns_with_metrics(company, start, end, ad_account),
        "can_manage": user_can(request, "ads.manage") and conn is not None and conn.can_manage,
    }
    return render(request, "ads/dashboard.html", ctx)


@company_required("ads.view")
def accounts(request):
    conn = services.connection(request.company)
    return render(request, "ads/accounts.html", {
        "conn": conn, "accounts": AdAccount.objects.filter(company=request.company).select_related("social_account"),
        "scopes": services.ads_scopes(), "redirect_uri": oauth.facebook_redirect_uri()})


@company_required("social.connect")
def account_edit(request, pk):
    acc = get_object_or_404(AdAccount, pk=pk, company=request.company)
    form = AdAccountForm(request.POST or None, instance=acc, company=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_action("ads.account_saved", request=request, obj=acc)
        messages.success(request, "Conta de anúncios salva.")
        return redirect("ads:accounts")
    return render(request, "ads/account_edit.html", {"form": form, "acc": acc})


@company_required("social.connect")
def connect(request):
    if not settings.FACEBOOK_APP_ID:
        messages.error(request, "O Facebook Login não está configurado (FACEBOOK_APP_ID).")
        return redirect("ads:accounts")
    state = oauth.create_state(request.user, request.company, "ads")
    params = {"client_id": settings.FACEBOOK_APP_ID, "redirect_uri": oauth.facebook_redirect_uri(), "state": state,
              "response_type": "code"}
    if settings.META_ADS_LOGIN_CONFIG_ID:
        params.update(config_id=settings.META_ADS_LOGIN_CONFIG_ID, override_default_response_type="true")
    else:
        params["scope"] = ",".join(services.ads_scopes())
    return redirect(oauth.FB_DIALOG_URL.format(version=settings.META_GRAPH_API_VERSION) + "?" + urlencode(params))


def oauth_callback(request):
    """Chamado pelo callback do Facebook quando o state é de anúncios (mesma URL de retorno já cadastrada)."""
    if request.GET.get("error"):
        messages.error(request, "Conexão com a conta de anúncios cancelada.")
        return redirect("ads:accounts")
    try:
        company = oauth.consume_state(request.GET.get("state"), request.user, "ads")
        token = oauth.exchange_facebook_code(request.GET.get("code", ""))
        conn = services.save_connection(company, request.user, token)
    except (oauth.OAuthError, services.AdsError) as exc:
        messages.error(request, str(exc))
        return redirect("ads:accounts")
    except (MetaAPIError, MetaTimeoutError) as exc:
        messages.error(request, f"A Meta retornou um erro: {exc}")
        return redirect("ads:accounts")
    log_action("ads.connected", request=request, company=company, obj=conn, data={"scopes": conn.granted_scopes})
    n = AdAccount.objects.filter(company=company).count()
    messages.success(request, f"Conta de anúncios conectada ({n} conta(s) encontrada(s)).")
    try:
        services.sync_company(company)
    except Exception:  # noqa: BLE001 — a sincronização também roda no agendador
        logger.warning("Primeira sincronização de anúncios falhou", exc_info=True)
    return redirect("ads:accounts")


@company_required("social.connect")
@require_POST
def disconnect_view(request):
    services.disconnect(request.company)
    log_action("ads.disconnected", request=request)
    messages.success(request, "Conta de anúncios desconectada do Axion.")
    return redirect("ads:accounts")


@company_required("ads.view")
@require_POST
def sync_now(request):
    try:
        if not AdAccount.objects.filter(company=request.company).exists():
            services.import_ad_accounts(request.company)
        n = services.sync_company(request.company)
        messages.success(request, f"Anúncios sincronizados ({n} registro(s) de métricas).")
    except (services.AdsError, MetaAPIError, MetaTimeoutError) as exc:
        messages.error(request, str(exc))
    return redirect(request.POST.get("next") or "ads:dashboard")


def _campaign(request, pk):
    return get_object_or_404(AdCampaign, pk=pk, company=request.company)


@company_required("ads.manage")
@require_POST
def campaign_status(request, pk):
    camp = _campaign(request, pk)
    active = request.POST.get("active") == "1"
    try:
        services.set_status(camp, active)
        log_action("ads.campaign_status", request=request, obj=camp, data={"active": active})
        messages.success(request, f"Campanha {'ativada' if active else 'pausada'}.")
    except (services.AdsError, MetaAPIError, MetaTimeoutError) as exc:
        messages.error(request, str(exc))
    return redirect(request.POST.get("next") or "ads:dashboard")


@company_required("ads.manage")
@require_POST
def campaign_budget(request, pk):
    camp = _campaign(request, pk)
    raw = (request.POST.get("daily_budget") or "").strip().replace(" ", "").replace("R$", "")
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    try:
        services.set_daily_budget(camp, raw)
        log_action("ads.campaign_budget", request=request, obj=camp, data={"daily_budget": str(raw)})
        messages.success(request, "Orçamento diário atualizado.")
    except (ValueError, ArithmeticError):
        messages.error(request, "Valor inválido.")
    except (services.AdsError, MetaAPIError, MetaTimeoutError) as exc:
        messages.error(request, str(exc))
    return redirect(request.POST.get("next") or "ads:dashboard")


@company_required("ads.manage")
def boost_pick(request):
    posts = (MediaInsight.objects.filter(company=request.company).exclude(media_product_type="STORY")
             .select_related("social_account").order_by("-posted_at")[:36])
    return render(request, "ads/boost_pick.html", {"posts": posts, "conn": services.connection(request.company)})


@company_required("ads.manage")
def boost(request, media_id):
    company = request.company
    media = MediaInsight.objects.filter(company=company, media_id=media_id).select_related("social_account").first()
    pub = Publication.objects.filter(company=company, external_id=media_id).first()
    if media is None and pub is None:
        raise Http404
    conn = services.connection(company)
    initial = {k: request.GET[k] for k in ("objective", "daily_budget", "days") if request.GET.get(k)}
    form = BoostForm(request.POST or None, company=company, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        targeting = services.build_targeting(d["cities"], d["radius_km"], d["age_min"], d["age_max"],
                                             [d["gender"]] if d.get("gender") else [])
        try:
            camp = services.boost_post(ad_account=d["ad_account"], media_id=media_id, user=request.user,
                                       objective=d["objective"], daily_budget=d["daily_budget"], days=d["days"],
                                       targeting=targeting, activate=d["activate"], publication=pub)
        except (services.AdsError, MetaAPIError, MetaTimeoutError) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Impulsionamento criado! A Meta revisa o anúncio (geralmente em minutos)."
                             if camp.is_active else "Impulsionamento criado pausado. Ative quando quiser.")
            return redirect("ads:dashboard")
    return render(request, "ads/boost.html", {"form": form, "media": media, "pub": pub, "conn": conn,
                                              "media_id": media_id})


@company_required("ads.manage")
def cities(request):
    q = (request.GET.get("q") or "").strip()
    if len(q) < 2:
        return JsonResponse({"results": []})
    try:
        return JsonResponse({"results": services.search_cities(request.company, q)})
    except (services.AdsError, MetaAPIError, MetaTimeoutError) as exc:
        return JsonResponse({"results": [], "error": str(exc)}, status=400)
