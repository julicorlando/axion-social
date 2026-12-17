"""Consultas agregadas de métricas, sempre filtradas por empresa."""

from collections import defaultdict
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Avg, Max, Min, Sum
from django.utils import timezone

from .models import AccountInsightSnapshot, MediaInsight

PERIODS = {
    "hoje": ("Hoje", 0), "7d": ("Últimos 7 dias", 7), "15d": ("Últimos 15 dias", 15), "30d": ("Últimos 30 dias", 30),
    "90d": ("Últimos 90 dias", 90), "mes": ("Mês atual", None), "mes_anterior": ("Mês anterior", None),
    "personalizado": ("Período personalizado", None),
}
WEEKDAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]


def resolve_period(request, tz):
    key = request.GET.get("periodo", "30d")
    today = timezone.now().astimezone(ZoneInfo(tz)).date()
    if key == "mes":
        start, end = today.replace(day=1), today
    elif key == "mes_anterior":
        end = today.replace(day=1) - timedelta(days=1)
        start = end.replace(day=1)
    elif key == "personalizado":
        try:
            start = date.fromisoformat(request.GET.get("inicio", ""))
            end = date.fromisoformat(request.GET.get("fim", ""))
        except ValueError:
            key, start, end = "30d", today - timedelta(days=29), today
    else:
        if key not in PERIODS:
            key = "30d"
        days = PERIODS[key][1]
        start, end = (today, today) if days == 0 else (today - timedelta(days=days - 1), today)
    return key, start, end


def account_summary(company, start, end, account=None):
    qs = AccountInsightSnapshot.objects.filter(company=company, date__gte=start, date__lte=end)
    if account:
        qs = qs.filter(social_account=account)
    agg = qs.aggregate(reach=Sum("reach"), views=Sum("views"), likes=Sum("likes"), comments=Sum("comments"),
                       shares=Sum("shares"), saves=Sum("saves"), interactions=Sum("total_interactions"),
                       profile_views=Sum("profile_views"), first_followers=Min("followers_count"),
                       last_followers=Max("followers_count"))
    agg["has_data"] = qs.exists()
    # Sem permissão de insights a Meta não informa curtidas/comentários da conta; usamos os contadores
    # públicos de cada publicação feita no período (dados reais, vindos da API).
    if agg["likes"] is None or agg["comments"] is None:
        mq = MediaInsight.objects.filter(company=company, posted_at__date__gte=start, posted_at__date__lte=end)
        if account:
            mq = mq.filter(social_account=account)
        if mq.exists():
            media_agg = mq.aggregate(likes=Sum("likes"), comments=Sum("comments"))
            if agg["likes"] is None:
                agg["likes"] = media_agg["likes"]
            if agg["comments"] is None:
                agg["comments"] = media_agg["comments"]
            agg["from_posts"] = True
    if agg["first_followers"] is not None and agg["last_followers"] is not None:
        first = qs.exclude(followers_count=None).order_by("date").first()
        last = qs.exclude(followers_count=None).order_by("-date").first()
        agg["followers_growth"] = (last.followers_count or 0) - (first.followers_count or 0)
    else:
        agg["followers_growth"] = None
    if agg["interactions"] is not None and agg["reach"]:
        agg["engagement_rate"] = round(agg["interactions"] * 100 / agg["reach"], 2)
    else:
        agg["engagement_rate"] = None
    return agg


def daily_series(company, start, end, account=None):
    qs = AccountInsightSnapshot.objects.filter(company=company, date__gte=start, date__lte=end)
    if account:
        qs = qs.filter(social_account=account)
    by_day = defaultdict(lambda: {"followers": None, "reach": None, "interactions": None})
    for s in qs.order_by("date"):
        d = by_day[s.date.isoformat()]
        if s.followers_count is not None:
            d["followers"] = (d["followers"] or 0) + s.followers_count
        if s.reach is not None:
            d["reach"] = (d["reach"] or 0) + s.reach
        if s.total_interactions is not None:
            d["interactions"] = (d["interactions"] or 0) + s.total_interactions
    labels = sorted(by_day)
    return {"labels": labels, "followers": [by_day[x]["followers"] for x in labels],
            "reach": [by_day[x]["reach"] for x in labels], "interactions": [by_day[x]["interactions"] for x in labels]}


def media_breakdown(company, start, end, tz, account=None):
    qs = MediaInsight.objects.filter(company=company, posted_at__date__gte=start, posted_at__date__lte=end)
    if account:
        qs = qs.filter(social_account=account)
    zone = ZoneInfo(tz)
    days = defaultdict(list)
    hours = defaultdict(list)
    formats = defaultdict(list)
    for m in qs:
        eng = m.engagement
        if eng is None or not m.posted_at:
            continue
        local = m.posted_at.astimezone(zone)
        days[local.weekday()].append(eng)
        hours[local.hour].append(eng)
        fmt = m.media_product_type or m.media_type or "OUTRO"
        names = {"FEED": "Feed", "REELS": "Reels", "STORY": "Stories", "CAROUSEL_ALBUM": "Carrossel"}
        formats[names.get(fmt, fmt.title())].append(eng)

    def avg(lst):
        return round(sum(lst) / len(lst), 1) if lst else None

    return {
        "weekdays": {"labels": WEEKDAYS, "values": [avg(days[i]) for i in range(7)]},
        "hours": {"labels": [f"{h}h" for h in range(24)], "values": [avg(hours[h]) for h in range(24)]},
        "formats": {"labels": list(formats), "values": [avg(v) for v in formats.values()],
                    "counts": [len(v) for v in formats.values()]},
        "top": sorted((m for m in qs if m.engagement is not None), key=lambda m: m.engagement, reverse=True)[:10],
        "count": qs.count(),
        "avg_reach": qs.aggregate(a=Avg("reach"))["a"],
    }


def monthly_comparison(company, months=6, account=None):
    today = timezone.now().date().replace(day=1)
    labels, reach, inter = [], [], []
    for i in range(months - 1, -1, -1):
        y, m = today.year, today.month - i
        while m <= 0:
            m += 12
            y -= 1
        start = date(y, m, 1)
        end = (start + timedelta(days=32)).replace(day=1)
        qs = AccountInsightSnapshot.objects.filter(company=company, date__gte=start, date__lt=end)
        if account:
            qs = qs.filter(social_account=account)
        agg = qs.aggregate(r=Sum("reach"), i=Sum("total_interactions"))
        labels.append(f"{m:02d}/{y}")
        reach.append(agg["r"])
        inter.append(agg["i"])
    return {"labels": labels, "reach": reach, "interactions": inter}
