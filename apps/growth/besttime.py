"""Melhor horário para postar, calculado com dados reais da conta.

Fontes (em ordem): seguidores online por hora (métrica ``online_followers`` da Meta, quando há permissão de
insights) e o desempenho das próprias publicações por dia da semana/horário. Sem dados suficientes,
exibimos uma referência genérica de mercado — sempre identificada como tal, nunca como métrica da conta.
"""
from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.utils import timezone

from apps.analytics.models import MediaInsight
from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError

WEEKDAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
REFERENCE_SLOTS = [(1, 12), (2, 19), (3, 12), (4, 19), (5, 11)]  # referência genérica (não é dado da conta)
MIN_POSTS = 8


def _score(m):
    if m.total_interactions is not None:
        return m.total_interactions
    parts = [m.likes, m.comments, m.saves, m.shares]
    return sum(p or 0 for p in parts) if any(p is not None for p in parts) else None


def online_followers(account):
    """Média de seguidores online por hora (0–23, fuso da empresa) ou None."""
    from apps.analytics.services import has_insights

    if not has_insights(account):
        return None
    key = f"axion:online:{account.pk}"
    if (hit := cache.get(key)) is not None:
        return hit or None
    tz = ZoneInfo(account.company.timezone or "America/Recife")
    hours = [0.0] * 24
    try:
        data = GraphClient.for_account(account).get(f"{account.external_id}/insights", metric="online_followers",
                                                    period="lifetime")
        values = (data.get("data") or [{}])[0].get("values", [])
        n = 0
        for v in values:
            for h, count in (v.get("value") or {}).items():
                # as horas vêm em UTC-8 (horário do Pacífico) segundo a documentação da Meta
                base = datetime(2024, 1, 1, int(h), tzinfo=ZoneInfo("America/Los_Angeles"))
                hours[base.astimezone(tz).hour] += count
            n += 1
        result = [round(x / n) for x in hours] if n and any(hours) else []
    except (MetaAPIError, MetaTimeoutError, ValueError, IndexError):
        result = []
    cache.set(key, result, 6 * 3600)
    return result or None


def analyze(company, account=None):
    tz = ZoneInfo(company.timezone or "America/Recife")
    qs = MediaInsight.objects.filter(company=company).exclude(posted_at=None)
    if account:
        qs = qs.filter(social_account=account)
    buckets = defaultdict(list)
    for m in qs:
        s = _score(m)
        if s is None:
            continue
        local = m.posted_at.astimezone(tz)
        buckets[(local.weekday(), local.hour)].append(s)
    grid = [[None] * 24 for _ in range(7)]
    for (d, h), vals in buckets.items():
        grid[d][h] = round(sum(vals) / len(vals), 1)
    n_posts = sum(len(v) for v in buckets.values())
    ranked = sorted(((sum(v) / len(v), d, h, len(v)) for (d, h), v in buckets.items()), reverse=True)
    top = [{"weekday": d, "day": WEEKDAYS[d], "hour": h, "score": round(s, 1), "posts": n} for s, d, h, n in ranked[:5]]
    online = None
    from apps.social_accounts.models import SocialAccount

    accounts = [account] if account else SocialAccount.objects.filter(company=company,
                                                                       status=SocialAccount.STATUS_CONNECTED)
    for acc in accounts:
        if online := online_followers(acc):
            break
    best_hours = sorted(range(24), key=lambda h: online[h], reverse=True)[:3] if online else []
    max_cell = max((c for row in grid for c in row if c is not None), default=0)
    return {"grid": grid, "max": max_cell, "top": top, "posts": n_posts, "enough": n_posts >= MIN_POSTS,
            "online": online, "online_max": max(online) if online else 0, "best_hours": sorted(best_hours),
            "weekdays": WEEKDAYS, "reference": [{"day": WEEKDAYS[d], "hour": h} for d, h in REFERENCE_SLOTS]}


def candidate_slots(company, account=None):
    """Lista de (dia_da_semana, hora) preferidos, do melhor para o pior."""
    data = analyze(company, account)
    slots = []
    if data["enough"]:
        slots = [(t["weekday"], t["hour"]) for t in data["top"]]
    if data["best_hours"]:
        slots += [(d, h) for h in data["best_hours"] for d in range(7) if (d, h) not in slots]
    return slots or REFERENCE_SLOTS


def next_slots(company, count, start=None, account=None, per_day=1, exclude=()):
    """Próximos ``count`` horários (UTC) seguindo os melhores slots e no máximo ``per_day`` por dia."""
    tz = ZoneInfo(company.timezone or "America/Recife")
    slots = candidate_slots(company, account)
    hours_by_day = defaultdict(list)
    for d, h in slots:
        hours_by_day[d].append(h)
    fallback_hours = sorted({h for _, h in slots}) or [12]
    cur = (start or timezone.now()).astimezone(tz).replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)
    taken = {e.astimezone(tz).date() for e in exclude}
    out, day = [], cur.date()
    while len(out) < count and (day - cur.date()).days < 120:
        hours = hours_by_day.get(day.weekday()) or ([] if len(hours_by_day) >= 3 else fallback_hours)
        used = 0
        for h in sorted(hours)[:per_day]:
            when = datetime(day.year, day.month, day.day, h, 0, tzinfo=tz)
            if when > cur and day not in taken and used < per_day:
                out.append(when.astimezone(ZoneInfo("UTC")))
                used += 1
                if len(out) >= count:
                    break
        day += timedelta(days=1)
    return out
