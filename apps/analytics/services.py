"""Sincronização de métricas reais via API oficial. Nada é estimado ou inventado."""

import logging
from datetime import datetime, time, timedelta
from datetime import timezone as dt_tz

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.instagram.client import GraphClient, MetaAPIError
from apps.instagram.oauth import handle_api_error_on_account, sync_profile
from apps.publications.models import Publication

from .models import AccountInsightSnapshot, MediaInsight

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
        else:
            values, unavailable = {}, list(ACCOUNT_METRICS)
        snap, _ = AccountInsightSnapshot.objects.update_or_create(
            social_account=account, date=day,
            defaults={"company": account.company, "followers_count": account.followers_count,
                      "follows_count": account.follows_count, "media_count": account.media_count,
                      "unavailable_metrics": unavailable, "synced_at": timezone.now(),
                      **{k: values.get(k) for k in ACCOUNT_METRICS}},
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
        values = {}
        if insights_ok and posted and posted >= recent:
            values, _ = _fetch_metrics(client, f"{item['id']}/insights", MEDIA_METRICS)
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
