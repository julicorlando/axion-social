"""Comparação com concorrentes via Business Discovery (API oficial; só perfis comerciais/criador)."""
from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError
from apps.social_accounts.models import SocialAccount

from .models import Competitor, CompetitorSnapshot

FIELDS = ("business_discovery.username({u}){{username,name,biography,profile_picture_url,followers_count,"
          "media_count,media.limit(30){{like_count,comments_count,timestamp,permalink,media_type,caption}}}}")


class CompetitorError(Exception):
    pass


def _account(company):
    acc = SocialAccount.objects.filter(company=company, status=SocialAccount.STATUS_CONNECTED).first()
    if not acc:
        raise CompetitorError("Conecte uma conta do Instagram para comparar concorrentes.")
    return acc


def fetch(competitor):
    acc = _account(competitor.company)
    username = competitor.username.strip().lstrip("@").lower()
    try:
        data = GraphClient.for_account(acc).get(acc.external_id, fields=FIELDS.format(u=username))
    except (MetaAPIError, MetaTimeoutError) as exc:
        msg = str(exc)
        if "business_discovery" in msg.lower() or "cannot be found" in msg.lower() or "110" in msg:
            msg = "Perfil não encontrado ou não é uma conta comercial/criador de conteúdo."
        competitor.last_error = msg[:300]
        competitor.save(update_fields=["last_error"])
        raise CompetitorError(msg) from exc
    bd = data.get("business_discovery") or {}
    if not bd:
        competitor.last_error = "Perfil profissional não localizado pela API."
        competitor.save(update_fields=["last_error"])
        raise CompetitorError(competitor.last_error)
    media = (bd.get("media") or {}).get("data", [])
    since = timezone.now() - timedelta(days=30)
    recent = [m for m in media if (dt := parse_datetime((m.get("timestamp") or "").replace("+0000", "+00:00")))
              and dt >= since]
    base = recent or media
    likes = [m.get("like_count") for m in base if m.get("like_count") is not None]
    comments = [m.get("comments_count") for m in base if m.get("comments_count") is not None]
    top = sorted(media, key=lambda m: (m.get("like_count") or 0) + (m.get("comments_count") or 0), reverse=True)[:3]
    competitor.name = bd.get("name", "")[:150]
    competitor.picture_url = bd.get("profile_picture_url", "") or ""
    competitor.biography = bd.get("biography", "") or ""
    competitor.last_error = ""
    competitor.save()
    snap, _ = CompetitorSnapshot.objects.update_or_create(
        competitor=competitor, date=timezone.localdate(),
        defaults={"followers": bd.get("followers_count"), "media_count": bd.get("media_count"),
                  "posts_30d": len(recent), "avg_likes": round(sum(likes) / len(likes), 1) if likes else None,
                  "avg_comments": round(sum(comments) / len(comments), 1) if comments else None,
                  "top_posts": [{"permalink": m.get("permalink"), "likes": m.get("like_count"),
                                 "comments": m.get("comments_count"), "type": m.get("media_type"),
                                 "caption": (m.get("caption") or "")[:140]} for m in top]})
    return snap


def own_snapshot(company):
    """Os mesmos indicadores da conta da empresa, para comparar lado a lado."""
    acc = _account(company)
    fake = Competitor(company=company, username=acc.username)
    try:
        data = GraphClient.for_account(acc).get(acc.external_id, fields=FIELDS.format(u=acc.username.lower()))
    except (MetaAPIError, MetaTimeoutError):
        return None
    bd = data.get("business_discovery") or {}
    if not bd:
        return None
    media = (bd.get("media") or {}).get("data", [])
    since = timezone.now() - timedelta(days=30)
    recent = [m for m in media if (dt := parse_datetime((m.get("timestamp") or "").replace("+0000", "+00:00")))
              and dt >= since]
    base = recent or media
    likes = [m.get("like_count") or 0 for m in base]
    comments = [m.get("comments_count") or 0 for m in base]
    snap = CompetitorSnapshot(competitor=fake, followers=bd.get("followers_count"), media_count=bd.get("media_count"),
                              posts_30d=len(recent), avg_likes=round(sum(likes) / len(likes), 1) if likes else None,
                              avg_comments=round(sum(comments) / len(comments), 1) if comments else None)
    return snap


def refresh_all(company=None):
    qs = Competitor.objects.all() if company is None else Competitor.objects.filter(company=company)
    ok = 0
    for c in qs.select_related("company"):
        try:
            fetch(c)
            ok += 1
        except CompetitorError:
            continue
    return ok
