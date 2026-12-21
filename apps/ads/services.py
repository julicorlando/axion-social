"""Integração com a Meta Marketing API (graph.facebook.com).

Exige o Facebook Login com ads_read (leitura) e ads_management (criar/pausar/alterar).
Valores monetários da API vêm na menor unidade da moeda (centavos) nos orçamentos
e em unidades decimais nas métricas (spend).
"""
import json
import logging
from datetime import datetime, timedelta
from datetime import timezone as dt_tz
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.instagram.client import GraphClient, MetaAPIError, request

from .models import ADS_SCOPES, AdAccount, AdCampaign, AdInsightDaily, AdsConnection

logger = logging.getLogger(__name__)
FB_HOST = "https://graph.facebook.com"
OBJECTIVE_OPTIMIZATION = {
    "OUTCOME_ENGAGEMENT": ("POST_ENGAGEMENT", "IMPRESSIONS"),
    "OUTCOME_AWARENESS": ("REACH", "IMPRESSIONS"),
    "OUTCOME_TRAFFIC": ("PROFILE_VISIT", "IMPRESSIONS"),
}
BOOST_OBJECTIVES = [
    ("OUTCOME_ENGAGEMENT", "Mais engajamento (curtidas, comentários, salvamentos)"),
    ("OUTCOME_AWARENESS", "Mais alcance (mostrar para o máximo de pessoas da região)"),
    ("OUTCOME_TRAFFIC", "Mais visitas ao perfil"),
]
RESULT_ACTIONS = {
    "OUTCOME_ENGAGEMENT": ["post_engagement"],
    "OUTCOME_TRAFFIC": ["link_click", "landing_page_view"],
    "OUTCOME_LEADS": ["lead", "onsite_conversion.lead_grouped",
                      "onsite_conversion.messaging_conversation_started_7d"],
    "OUTCOME_SALES": ["purchase", "offsite_conversion.fb_pixel_purchase"],
    "OUTCOME_APP_PROMOTION": ["mobile_app_install"],
}
MAX_BOOST_DAILY = Decimal("2000")
MAX_BOOST_DAYS = 60


class AdsError(Exception):
    pass


def ads_scopes():
    return list(getattr(settings, "META_ADS_SCOPES", ADS_SCOPES))


def connection(company):
    return AdsConnection.objects.filter(company=company).first()


def client_for(company, need_manage=False):
    conn = connection(company)
    if conn is None or not conn.access_token:
        raise AdsError("Conecte a conta de anúncios do Facebook primeiro (Tráfego pago → Contas de anúncio).")
    if need_manage and not conn.can_manage:
        raise AdsError("Falta a permissão ads_management. Reconecte e aceite gerenciar anúncios.")
    if not conn.can_read:
        raise AdsError("Falta a permissão ads_read. Reconecte e aceite ler os anúncios.")
    return GraphClient(conn.access_token, FB_HOST)


def _cents(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _money_from_cents(v):
    return (Decimal(str(v)) / 100).quantize(Decimal("0.01")) if v not in (None, "", "0", 0) else None


def _paged(client, path, **params):
    data = client.get(path, **params)
    items = list(data.get("data", []))
    while (data.get("paging") or {}).get("next") and len(items) < 2000:
        after = (data.get("paging") or {}).get("cursors", {}).get("after")
        if not after:
            break
        data = client.get(path, after=after, **params)
        items.extend(data.get("data", []))
    return items


# Conexão ----------------------------------------------------------------------

def save_connection(company, user, token_data):
    """Grava o token vindo do Facebook Login e importa as contas de anúncio."""
    token = token_data.get("access_token")
    if not token:
        raise AdsError("A Meta não devolveu o token de acesso.")
    app_token = f"{settings.FACEBOOK_APP_ID}|{settings.FACEBOOK_APP_SECRET}"
    info = request("GET", f"{FB_HOST}/{settings.META_GRAPH_API_VERSION}/debug_token",
                   params={"input_token": token, "access_token": app_token}).get("data", {})
    scopes = set(info.get("scopes") or [])
    if not scopes & set(ADS_SCOPES):
        raise AdsError("A permissão de anúncios (ads_read/ads_management) não foi concedida. "
                       "Reconecte e marque as contas de anúncio.")
    me = GraphClient(token, FB_HOST).get("me", fields="id,name")
    expires = None
    if token_data.get("expires_in"):
        expires = timezone.now() + timedelta(seconds=int(token_data["expires_in"]))
    elif info.get("expires_at"):
        expires = datetime.fromtimestamp(info["expires_at"], tz=dt_tz.utc)
    conn, _ = AdsConnection.objects.update_or_create(company=company, defaults={
        "access_token": token, "fb_user_id": me.get("id", ""), "fb_user_name": me.get("name", ""),
        "granted_scopes": sorted(scopes), "expires_at": expires, "connected_by": user, "last_error": ""})
    import_ad_accounts(company)
    return conn


def import_ad_accounts(company):
    client = client_for(company)
    items = _paged(client, "me/adaccounts", fields="id,name,currency,timezone_name,account_status,amount_spent",
                   limit=100)
    seen = []
    for it in items:
        acc, created = AdAccount.objects.update_or_create(company=company, act_id=it["id"], defaults={
            "name": it.get("name", ""), "currency": it.get("currency", "BRL"),
            "timezone_name": it.get("timezone_name", ""), "account_status": it.get("account_status") or 1,
            "amount_spent": _money_from_cents(it.get("amount_spent")) or Decimal("0")})
        seen.append(acc.pk)
    accounts = AdAccount.objects.filter(company=company, pk__in=seen)
    if accounts and not accounts.filter(is_active=True).exists():
        first = accounts.filter(account_status=1).first() or accounts.first()
        first.is_active = True
        first.social_account = company.social_accounts.order_by("pk").first()
        first.save(update_fields=["is_active", "social_account"])
    return len(items)


def disconnect(company):
    AdsConnection.objects.filter(company=company).delete()


# Sincronização ------------------------------------------------------------------

def _result_count(objective, actions, reach):
    if objective == "OUTCOME_AWARENESS":
        return reach
    for key in RESULT_ACTIONS.get(objective, []):
        if actions.get(key):
            return int(actions[key])
    return 0


def sync_ad_account(ad_account, days=30):
    client = client_for(ad_account.company)
    now = timezone.now()
    for it in _paged(client, f"{ad_account.act_id}/campaigns", limit=200,
                     fields="id,name,objective,status,effective_status,daily_budget,lifetime_budget,"
                            "start_time,stop_time"):
        daily, lifetime = _money_from_cents(it.get("daily_budget")), _money_from_cents(it.get("lifetime_budget"))
        AdCampaign.objects.update_or_create(ad_account=ad_account, campaign_id=it["id"], defaults={
            "company": ad_account.company, "name": it.get("name", "")[:300], "objective": it.get("objective", ""),
            "status": it.get("status", ""), "effective_status": it.get("effective_status", ""),
            "daily_budget": daily, "lifetime_budget": lifetime, "budget_on_adset": not (daily or lifetime),
            "start_time": parse_datetime(it["start_time"]) if it.get("start_time") else None,
            "stop_time": parse_datetime(it["stop_time"]) if it.get("stop_time") else None, "last_synced_at": now})
    campaigns = {c.campaign_id: c for c in AdCampaign.objects.filter(ad_account=ad_account)}
    today = timezone.localdate()
    rows = _paged(client, f"{ad_account.act_id}/insights", level="campaign", time_increment=1, limit=500,
                  fields="campaign_id,spend,impressions,reach,clicks,actions",
                  time_range=json.dumps({"since": str(today - timedelta(days=days)), "until": str(today)}))
    n = 0
    for r in rows:
        camp = campaigns.get(r.get("campaign_id"))
        day = parse_date(r.get("date_start") or "")
        if camp is None or day is None:
            continue
        actions = {a["action_type"]: int(float(a.get("value") or 0)) for a in r.get("actions") or []}
        reach = int(r.get("reach") or 0)
        AdInsightDaily.objects.update_or_create(campaign=camp, date=day, defaults={
            "company": ad_account.company, "spend": Decimal(str(r.get("spend") or "0")),
            "impressions": int(r.get("impressions") or 0), "reach": reach, "clicks": int(r.get("clicks") or 0),
            "actions": actions, "results": _result_count(camp.objective, actions, reach), "synced_at": now})
        n += 1
    ad_account.last_synced_at, ad_account.last_error = now, ""
    ad_account.save(update_fields=["last_synced_at", "last_error"])
    return n


def sync_company(company):
    total = 0
    for acc in AdAccount.objects.filter(company=company, is_active=True):
        try:
            total += sync_ad_account(acc)
        except (MetaAPIError, AdsError) as exc:
            acc.last_error = str(exc)[:500]
            acc.save(update_fields=["last_error"])
            logger.warning("Falha ao sincronizar anúncios %s: %s", acc, exc)
            if isinstance(exc, MetaAPIError) and exc.is_auth_error:
                AdsConnection.objects.filter(company=company).update(last_error=str(exc)[:500])
    return total


# Ações -------------------------------------------------------------------------

def set_status(campaign, active):
    client = client_for(campaign.company, need_manage=True)
    status = "ACTIVE" if active else "PAUSED"
    client.post(campaign.campaign_id, status=status)
    campaign.status = status
    campaign.save(update_fields=["status", "updated_at"])
    return campaign


def set_daily_budget(campaign, value):
    value = Decimal(str(value))
    if value < 1 or value > MAX_BOOST_DAILY * 5:
        raise AdsError("Orçamento diário inválido.")
    client = client_for(campaign.company, need_manage=True)
    if not campaign.budget_on_adset:
        if campaign.lifetime_budget and not campaign.daily_budget:
            raise AdsError("Esta campanha usa orçamento total. Altere pelo Gerenciador de Anúncios.")
        client.post(campaign.campaign_id, daily_budget=_cents(value))
    else:
        adsets = client.get(f"{campaign.campaign_id}/adsets", fields="id,daily_budget").get("data", [])
        with_daily = [a for a in adsets if a.get("daily_budget")]
        if len(with_daily) != 1:
            raise AdsError("A campanha tem vários conjuntos de anúncios. Altere o orçamento pelo Gerenciador.")
        client.post(with_daily[0]["id"], daily_budget=_cents(value))
    campaign.daily_budget = value
    campaign.save(update_fields=["daily_budget", "updated_at"])
    return campaign


def search_cities(company, q):
    client = client_for(company)
    data = client.get("search", type="adgeolocation", location_types=json.dumps(["city"]), q=q, country_code="BR",
                      limit=8)
    return [{"key": c["key"], "label": f"{c.get('name')}, {c.get('region', '')}".strip(", ")}
            for c in data.get("data", []) if c.get("key")]


def build_targeting(cities, radius_km, age_min, age_max, genders):
    geo = {"countries": ["BR"]}
    if cities:
        geo = {"cities": [{"key": str(k), "radius": int(radius_km), "distance_unit": "kilometer"} for k in cities]}
    t = {"geo_locations": geo, "age_min": int(age_min), "age_max": int(age_max),
         "publisher_platforms": ["instagram"], "instagram_positions": ["stream", "story", "reels", "explore"],
         "targeting_automation": {"advantage_audience": 0}}
    if genders:
        t["genders"] = [int(g) for g in genders]
    return t


def boost_post(*, ad_account, media_id, user, objective, daily_budget, days, targeting, activate, publication=None,
               name=""):
    """Impulsiona um post já publicado no Instagram: campanha → conjunto → criativo → anúncio.

    Tudo é criado pausado; só ativa no fim se ``activate``. Se algo falhar, a campanha criada é apagada.
    """
    daily_budget = Decimal(str(daily_budget))
    days = int(days)
    if objective not in OBJECTIVE_OPTIMIZATION:
        raise AdsError("Objetivo inválido.")
    if not (Decimal("6") <= daily_budget <= MAX_BOOST_DAILY):
        raise AdsError("O orçamento diário precisa ficar entre R$ 6 e R$ 2.000.")
    if not 1 <= days <= MAX_BOOST_DAYS:
        raise AdsError(f"A duração precisa ficar entre 1 e {MAX_BOOST_DAYS} dias.")
    ig = ad_account.social_account
    if ig is None:
        raise AdsError("Escolha o Instagram que aparece nos anúncios em Contas de anúncio.")
    client = client_for(ad_account.company, need_manage=True)
    act = ad_account.act_id
    label = name or f"Axion · Impulsionar {media_id} · {timezone.localdate():%d/%m}"
    optimization, billing = OBJECTIVE_OPTIMIZATION[objective]
    start = timezone.now() + timedelta(minutes=10)
    end = start + timedelta(days=days)
    campaign_id = None
    try:
        campaign_id = client.post(f"{act}/campaigns", name=label, objective=objective, status="PAUSED",
                                  special_ad_categories="[]", is_adset_budget_sharing_enabled="false")["id"]
        adset_params = {
            "name": label + " · público", "campaign_id": campaign_id, "daily_budget": _cents(daily_budget),
            "billing_event": billing, "optimization_goal": optimization, "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
            "start_time": start.isoformat(), "end_time": end.isoformat(), "targeting": json.dumps(targeting),
            "status": "ACTIVE"}
        if objective == "OUTCOME_TRAFFIC":
            adset_params["destination_type"] = "INSTAGRAM_PROFILE"
        adset_id = client.post(f"{act}/adsets", **adset_params)["id"]
        creative = {"name": label + " · criativo", "source_instagram_media_id": media_id,
                    "instagram_user_id": ig.external_id}
        if ad_account.page_id:
            creative["object_id"] = ad_account.page_id
        creative_id = client.post(f"{act}/adcreatives", **creative)["id"]
        client.post(f"{act}/ads", name=label + " · anúncio", adset_id=adset_id,
                    creative=json.dumps({"creative_id": creative_id}), status="ACTIVE")
        if activate:
            client.post(campaign_id, status="ACTIVE")
    except MetaAPIError as exc:
        if campaign_id:
            try:
                client.delete(campaign_id)
            except MetaAPIError:
                logger.warning("Não foi possível apagar a campanha incompleta %s", campaign_id)
        raise AdsError(f"A Meta recusou o impulsionamento: {exc}") from exc
    with transaction.atomic():
        camp = AdCampaign.objects.create(
            company=ad_account.company, ad_account=ad_account, campaign_id=campaign_id, name=label,
            objective=objective, status="ACTIVE" if activate else "PAUSED", daily_budget=daily_budget,
            budget_on_adset=True, start_time=start, stop_time=end, created_by_axion=True, source_media_id=media_id,
            publication=publication)
    from apps.audit.services import log_action

    log_action("ads.boost_created", user=user, company=ad_account.company, obj=camp,
               data={"media_id": media_id, "daily_budget": str(daily_budget), "days": days, "activate": activate})
    return camp


# Painel ------------------------------------------------------------------------

def summary(company, start, end, ad_account=None):
    from django.db.models import Sum

    qs = AdInsightDaily.objects.filter(company=company, date__gte=start, date__lte=end)
    if ad_account:
        qs = qs.filter(campaign__ad_account=ad_account)
    agg = qs.aggregate(spend=Sum("spend"), impressions=Sum("impressions"), reach=Sum("reach"), clicks=Sum("clicks"),
                       results=Sum("results"))
    spend = agg["spend"] or Decimal("0")
    imp, clicks, results = agg["impressions"] or 0, agg["clicks"] or 0, agg["results"] or 0
    out = {**agg, "spend": spend, "impressions": imp, "clicks": clicks, "results": results,
           "ctr": round(clicks * 100 / imp, 2) if imp else None,
           "cpc": (spend / clicks).quantize(Decimal("0.01")) if clicks else None,
           "cpm": (spend * 1000 / imp).quantize(Decimal("0.01")) if imp else None,
           "cpr": (spend / results).quantize(Decimal("0.01")) if results else None}
    by_day = {}
    for row in qs.values("date").annotate(s=Sum("spend"), r=Sum("results")).order_by("date"):
        by_day[row["date"]] = row
    days, cur = [], start
    while cur <= end:
        row = by_day.get(cur, {})
        days.append({"date": cur.strftime("%d/%m"), "spend": float(row.get("s") or 0), "results": row.get("r") or 0})
        cur += timedelta(days=1)
    out["series"] = days
    return out


def campaigns_with_metrics(company, start, end, ad_account=None):
    from django.db.models import Q, Sum

    period = Q(daily__date__gte=start, daily__date__lte=end)
    qs = AdCampaign.objects.filter(company=company).select_related("ad_account")
    if ad_account:
        qs = qs.filter(ad_account=ad_account)
    qs = qs.annotate(p_spend=Sum("daily__spend", filter=period), p_results=Sum("daily__results", filter=period),
                     p_clicks=Sum("daily__clicks", filter=period), p_impr=Sum("daily__impressions", filter=period),
                     p_reach=Sum("daily__reach", filter=period))
    rows = list(qs)
    for c in rows:
        c.p_cpr = (c.p_spend / c.p_results).quantize(Decimal("0.01")) if c.p_spend and c.p_results else None
        c.p_ctr = round(c.p_clicks * 100 / c.p_impr, 2) if c.p_clicks and c.p_impr else None
    rows.sort(key=lambda c: (c.status != "ACTIVE", -(c.p_spend or 0)))
    return rows
