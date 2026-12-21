"""Sincronização de métricas reais via API oficial. Nada é estimado ou inventado."""

import logging
from datetime import datetime, time, timedelta
from datetime import timezone as dt_tz

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.instagram.client import GraphClient, MetaAPIError
from apps.instagram.oauth import handle_api_error_on_account, sync_profile
from apps.publications.models import Publication

from .models import AccountInsightSnapshot, AudienceSnapshot, MediaInsight

logger = logging.getLogger(__name__)

ACCOUNT_METRICS = ["reach", "views", "profile_views", "accounts_engaged", "total_interactions", "likes", "comments",
                   "shares", "saves"]
MEDIA_METRICS = ["reach", "views", "likes", "comments", "shares", "saved", "total_interactions"]


def _total_values(data):
    out = {}
    for item in data.get("data", []):
        tv = item.get("total_value") or {}
        if "value" in tv:
            out[item["name"]] = tv["value"]
        elif item.get("values"):
            out[item["name"]] = item["values"][-1].get("value")
    return out


def _fetch_metrics(client, path, metrics, **params):
    """Busca métricas em lote; se a API recusar, tenta uma a uma."""
    try:
        return _total_values(client.get(path, metric=",".join(metrics), **params)), []
    except MetaAPIError as exc:
        if exc.is_auth_error:
            raise
    values, unavailable = {}, []
    for m in metrics:
        try:
            values.update(_total_values(client.get(path, metric=m, **params)))
        except MetaAPIError as exc:
            if exc.is_auth_error:
                raise
            unavailable.append(m)
    return values, unavailable


REELS_EXTRA = ["ig_reels_avg_watch_time", "ig_reels_video_view_total_time", "reels_skip_rate"]
FEED_EXTRA = ["profile_visits", "follows"]


def _breakdown(client, path, metric, breakdown, **params):
    """Valores de uma métrica quebrada por dimensão: {"FOLLOWER": 10, ...}. {} se indisponível."""
    try:
        data = client.get(path, metric=metric, breakdown=breakdown, metric_type="total_value", **params)
    except MetaAPIError as exc:
        if exc.is_auth_error:
            raise
        return None
    out = {}
    for item in data.get("data", []):
        for bd in (item.get("total_value") or {}).get("breakdowns", []):
            for r in bd.get("results", []):
                key = "|".join(str(v) for v in r.get("dimension_values", [])) or "?"
                out[key] = out.get(key, 0) + (r.get("value") or 0)
    return out


def _account_extras(client, account, since, until):
    path = f"{account.external_id}/insights"
    extras = {}
    fu = _breakdown(client, path, "follows_and_unfollows", "follow_type", period="day", since=since, until=until)
    if fu is not None:
        extras["new_followers"] = fu.get("FOLLOWER", 0)
        extras["lost_followers"] = fu.get("NON_FOLLOWER", 0)
    taps = _breakdown(client, path, "profile_links_taps", "contact_button_type", period="day", since=since, until=until)
    if taps is not None:
        extras["profile_link_taps"] = {k: v for k, v in taps.items() if v}
    return extras


def sync_audience(account):
    """Demografia (cidades, idade, gênero, países) de seguidores e de quem interagiu. Precisa de 100+ seguidores."""
    if not account.is_usable or not has_insights(account):
        return 0
    client = GraphClient.for_account(account)
    n = 0
    for metric, _ in AudienceSnapshot.METRICS:
        for breakdown, _ in AudienceSnapshot.BREAKDOWNS:
            error, data = "", {}
            try:
                res = client.get(f"{account.external_id}/insights", metric=metric, period="lifetime",
                                 timeframe="this_month", breakdown=breakdown, metric_type="total_value")
                for item in res.get("data", []):
                    for bd in (item.get("total_value") or {}).get("breakdowns", []):
                        for r in bd.get("results", []):
                            key = "|".join(str(v) for v in r.get("dimension_values", []))
                            data[key] = data.get(key, 0) + (r.get("value") or 0)
            except MetaAPIError as exc:
                if exc.is_auth_error:
                    raise
                error = str(exc)[:300]
            AudienceSnapshot.objects.update_or_create(
                social_account=account, metric=metric, breakdown=breakdown,
                defaults={"company": account.company, "data": data, "error": error, "synced_at": timezone.now()})
            n += 1
    return n


def sync_account(account, day=None, with_media=True):
    if not account.is_usable:
        return None
    try:
        sync_profile(account)
        client = GraphClient.for_account(account)
        day = day or (timezone.now().astimezone(dt_tz.utc).date() - timedelta(days=1))
        since = int(datetime.combine(day, time.min, tzinfo=dt_tz.utc).timestamp())
        until = since + 86400
        if has_insights(account):
            values, unavailable = _fetch_metrics(client, f"{account.external_id}/insights", ACCOUNT_METRICS,
                                                 period="day", metric_type="total_value", since=since, until=until)
            values.update(_account_extras(client, account, since, until))
        else:
            values, unavailable = {}, list(ACCOUNT_METRICS)
        extra_fields = {k: values[k] for k in ("new_followers", "lost_followers", "profile_link_taps") if k in values}
        snap, _ = AccountInsightSnapshot.objects.update_or_create(
            social_account=account, date=day,
            defaults={"company": account.company, "followers_count": account.followers_count,
                      "follows_count": account.follows_count, "media_count": account.media_count,
                      "unavailable_metrics": unavailable, "synced_at": timezone.now(),
                      **{k: values.get(k) for k in ACCOUNT_METRICS}, **extra_fields},
        )
        # snapshot do dia atual com seguidores (para a curva de crescimento)
        AccountInsightSnapshot.objects.update_or_create(
            social_account=account, date=timezone.now().astimezone(dt_tz.utc).date(),
            defaults={"company": account.company, "followers_count": account.followers_count,
                      "follows_count": account.follows_count, "media_count": account.media_count},
        )
        if with_media:
            sync_media(account, client)
        return snap
    except MetaAPIError as exc:
        handle_api_error_on_account(account, exc)
        account.last_error = str(exc)
        account.save(update_fields=["last_error"])
        logger.warning("Falha ao sincronizar métricas de %s: %s", account, exc)
        return None


INSIGHT_SCOPES = ("instagram_business_manage_insights", "instagram_manage_insights")


def has_insights(account):
    return account.has_scope(*INSIGHT_SCOPES)


def sync_media(account, client=None, limit=30, max_items=500, insights_days=30):
    """Todas as publicações da conta (paginando), com métricas das mais recentes quando houver permissão."""
    client = client or GraphClient.for_account(account)
    fields = ("id,caption,media_type,media_product_type,permalink,timestamp,thumbnail_url,media_url,"
              "like_count,comments_count")
    data = client.get(f"{account.external_id}/media", fields=fields, limit=min(limit, 100))
    items, after = list(data.get("data", [])), (data.get("paging") or {}).get("cursors", {}).get("after")
    while after and (data.get("paging") or {}).get("next") and len(items) < max_items:
        data = client.get(f"{account.external_id}/media", fields=fields, limit=100, after=after)
        items.extend(data.get("data", []))
        after = (data.get("paging") or {}).get("cursors", {}).get("after")
    insights_ok = has_insights(account)
    recent = timezone.now() - timedelta(days=insights_days)
    for item in items:
        posted = parse_datetime((item.get("timestamp") or "").replace("+0000", "+00:00"))
        values, actions = {}, None
        product = item.get("media_product_type", "")
        if insights_ok and posted and posted >= recent:
            values, _ = _fetch_metrics(client, f"{item['id']}/insights", MEDIA_METRICS)
            if product == "REELS":
                extra, _ = _fetch_metrics(client, f"{item['id']}/insights", REELS_EXTRA)
            else:
                extra, _ = _fetch_metrics(client, f"{item['id']}/insights", FEED_EXTRA)
                actions = _breakdown(client, f"{item['id']}/insights", "profile_activity", "action_type")
            values.update(extra)
        pub = Publication.objects.filter(social_account=account, external_id=item["id"]).first()
        defaults = {
            "company": account.company, "publication": pub, "media_type": item.get("media_type", ""),
            "media_product_type": item.get("media_product_type", ""), "caption": item.get("caption", "") or "",
            "permalink": item.get("permalink", ""),
            "thumbnail_url": item.get("thumbnail_url")
            or (item.get("media_url") if item.get("media_type") == "IMAGE" else "") or "",
            "posted_at": posted, "likes": values.get("likes", item.get("like_count")),
            "comments": values.get("comments", item.get("comments_count")), "synced_at": timezone.now(),
        }
        for field, key in (("reach", "reach"), ("views", "views"), ("shares", "shares"), ("saves", "saved"),
                           ("total_interactions", "total_interactions")):
            if values.get(key) is not None:
                defaults[field] = values[key]
        for field, key in (("avg_watch_time_ms", "ig_reels_avg_watch_time"),
                           ("watch_time_total_ms", "ig_reels_video_view_total_time"), ("skip_rate", "reels_skip_rate"),
                           ("profile_visits", "profile_visits"), ("follows", "follows")):
            if values.get(key) is not None:
                defaults[field] = values[key]
        if actions:
            defaults["profile_actions"] = {k: v for k, v in actions.items() if v}
        MediaInsight.objects.update_or_create(social_account=account, media_id=item["id"], defaults=defaults)
    return len(items)


def backfill_account(account, days=30):
    """Histórico diário de métricas da conta (até 30 dias), quando a permissão de insights existe."""
    if not account.is_usable or not has_insights(account):
        return 0
    today = timezone.now().astimezone(dt_tz.utc).date()
    n = 0
    for i in range(days, 0, -1):
        if sync_account(account, day=today - timedelta(days=i), with_media=False):
            n += 1
    sync_media(account)
    return n
