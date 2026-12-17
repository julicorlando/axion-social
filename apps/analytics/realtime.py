"""Sincronização contínua com o Instagram (quase em tempo real).

Três camadas, todas pela API oficial:

1. Webhooks da Meta (instantâneo) — comentários e menções chegam em ``/webhooks/meta/``.
2. Sincronização rápida (a cada poucos minutos) — perfil, últimas mídias com curtidas/comentários e
   comentários novos das publicações recentes. Também cobre o que foi postado direto no app.
3. Métricas recentes (a cada 30 min) — insights das mídias dos últimos dias.

O consumo de chamadas é limitado: comentários só são buscados para mídias cujo contador mudou.
"""
import logging
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError
from apps.instagram.oauth import handle_api_error_on_account, sync_profile
from apps.publications.models import Publication, PublicationStatus

from .models import MediaInsight
from .services import MEDIA_METRICS, _fetch_metrics

logger = logging.getLogger(__name__)

MEDIA_FIELDS = ("id,caption,media_type,media_product_type,permalink,timestamp,thumbnail_url,media_url,"
                "like_count,comments_count")
COMMENT_SCOPES = ("instagram_business_manage_comments", "instagram_manage_comments")
LOCK_TTL = 240


def _dt(value):
    return parse_datetime((value or "").replace("+0000", "+00:00")) if value else None


def _lock(key):
    return cache.add(f"axion:sync:{key}", 1, LOCK_TTL)


def _unlock(key):
    cache.delete(f"axion:sync:{key}")


def quick_sync(account, media_limit=25):
    """Perfil + últimas mídias + comentários novos. Retorna um resumo do que mudou."""
    if not account.is_usable or not _lock(f"quick:{account.pk}"):
        return None
    summary = {"midias": 0, "novas": 0, "comentarios": 0}
    try:
        sync_profile(account)
        client = GraphClient.for_account(account)
        items = client.get(f"{account.external_id}/media", fields=MEDIA_FIELDS, limit=media_limit).get("data", [])
        recent_limit = timezone.now() - timedelta(days=14)
        for item in items:
            mi = MediaInsight.objects.filter(social_account=account, media_id=item["id"]).first()
            old_comments = mi.comments if mi else None
            pub = Publication.objects.filter(social_account=account, external_id=item["id"]).first()
            defaults = {
                "company": account.company, "publication": pub, "media_type": item.get("media_type", ""),
                "media_product_type": item.get("media_product_type", ""), "caption": item.get("caption", "") or "",
                "permalink": item.get("permalink", ""),
                "thumbnail_url": item.get("thumbnail_url")
                or (item.get("media_url") if item.get("media_type") == "IMAGE" else "") or "",
                "posted_at": _dt(item.get("timestamp")),
                "likes": item.get("like_count", mi.likes if mi else None),
                "comments": item.get("comments_count", old_comments),
                "synced_at": timezone.now(),
            }
            mi, created = MediaInsight.objects.update_or_create(social_account=account, media_id=item["id"],
                                                                defaults=defaults)
            summary["midias"] += 1
            summary["novas"] += int(created)
            if pub and pub.status == PublicationStatus.PUBLICADO and not pub.permalink and mi.permalink:
                pub.permalink = mi.permalink
                pub.save(update_fields=["permalink"])
            changed = created or (mi.comments or 0) != (old_comments or 0)
            if (changed and (mi.comments or 0) > 0 and mi.posted_at and mi.posted_at >= recent_limit
                    and account.has_scope(*COMMENT_SCOPES)):
                summary["comentarios"] += sync_comments_for_media(account, client, item["id"])
        try:
            from apps.inbox.messaging import can_message, sync_conversations

            if can_message(account):
                summary["conversas"] = sync_conversations(account, limit=10)
        except Exception as exc:  # noqa: BLE001 — mensagens não podem travar o restante da sincronização
            logger.info("Sincronização de mensagens indisponível para %s: %s", account, exc)
        synced_at = timezone.now()
        cache.set(f"axion:last-sync:{account.company_id}", synced_at, None)
        cache.set(f"axion:last-sync-account:{account.company_id}:{account.pk}", synced_at, None)
        return summary
    except MetaAPIError as exc:
        handle_api_error_on_account(account, exc)
        logger.warning("Sincronização rápida falhou para %s: %s", account, exc)
        return None
    except MetaTimeoutError as exc:
        logger.warning("Tempo esgotado na sincronização de %s: %s", account, exc)
        return None
    finally:
        _unlock(f"quick:{account.pk}")


def sync_comments_for_media(account, client, media_id):
    from apps.inbox.models import InstagramComment

    n = 0
    data = client.get(f"{media_id}/comments", fields="id,text,username,timestamp,hidden,from,"
                                                     "replies{id,text,username,timestamp,from}", limit=50)
    for c in data.get("data", []):
        rows = [(c, "")] + [(r, c["id"]) for r in (c.get("replies") or {}).get("data", [])]
        for row, parent in rows:
            obj, created = InstagramComment.objects.update_or_create(
                social_account=account, comment_id=row["id"],
                defaults={"company": account.company, "media_id": media_id, "parent_id": parent,
                          "username": row.get("username", ""), "text": row.get("text", ""),
                          "is_hidden": bool(row.get("hidden")), "commented_at": _dt(row.get("timestamp")),
                          "is_own": (row.get("from") or {}).get("id") == account.external_id})
            n += int(created)
            if created and not obj.is_own and obj.commented_at and \
                    timezone.now() - obj.commented_at < timedelta(hours=2):
                from apps.inbox.messaging import handle_comment

                handle_comment(account, obj)
    return n


def recent_insights(account, days=7):
    """Insights das mídias publicadas nos últimos `days` dias."""
    from .services import has_insights

    if not account.is_usable or not has_insights(account) or not _lock(f"insights:{account.pk}"):
        return 0
    try:
        client = GraphClient.for_account(account)
        since = timezone.now() - timedelta(days=days)
        n = 0
        for mi in MediaInsight.objects.filter(social_account=account, posted_at__gte=since):
            values, _ = _fetch_metrics(client, f"{mi.media_id}/insights", MEDIA_METRICS)
            for field, key in (("reach", "reach"), ("views", "views"), ("likes", "likes"), ("comments", "comments"),
                               ("shares", "shares"), ("saves", "saved"), ("total_interactions", "total_interactions")):
                if values.get(key) is not None:
                    setattr(mi, field, values[key])
            mi.synced_at = timezone.now()
            mi.save()
            n += 1
        return n
    except MetaAPIError as exc:
        handle_api_error_on_account(account, exc)
        return 0
    except MetaTimeoutError:
        return 0
    finally:
        _unlock(f"insights:{account.pk}")


def last_sync(company, account=None):
    if account is not None:
        if account.company_id != company.pk:
            return None
        return cache.get(f"axion:last-sync-account:{company.pk}:{account.pk}")
    return cache.get(f"axion:last-sync:{company.pk}")
