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


TAP_LABELS = {"CALL": "Ligar", "TEXT": "Mensagem (SMS/WhatsApp)", "EMAIL": "E-mail", "DIRECTION": "Como chegar",
              "BOOK_NOW": "Agendar", "INSTANT_EXPERIENCE": "Experiência instantânea", "UNDEFINED": "Outros"}
ACTION_LABELS = {"BIO_LINK_CLICKED": "Clique no link da bio", "CALL": "Ligar", "DIRECTION": "Como chegar",
                 "EMAIL": "E-mail", "TEXT": "Mensagem", "OTHER": "Outros"}


def followers_flow(company, start, end, account=None):
    """Novos seguidores x deixaram de seguir + toques nos botões do perfil, somados no período."""
    from .models import AccountInsightSnapshot

    qs = AccountInsightSnapshot.objects.filter(company=company, date__gte=start, date__lte=end)
    if account:
        qs = qs.filter(social_account=account)
    new = lost = 0
    has = False
    taps = {}
    for s in qs.only("new_followers", "lost_followers", "profile_link_taps"):
        if s.new_followers is not None:
            has = True
            new += s.new_followers
            lost += s.lost_followers or 0
        for k, v in (s.profile_link_taps or {}).items():
            taps[k] = taps.get(k, 0) + v
    return {"available": has, "new": new, "lost": lost, "net": new - lost,
            "taps": sorted(((TAP_LABELS.get(k, k), v) for k, v in taps.items()), key=lambda x: -x[1])}


def reels_retention(company, start, end, tz, account=None):
    from .models import MediaInsight

    qs = MediaInsight.objects.filter(company=company, media_product_type="REELS", posted_at__date__gte=start,
                                     posted_at__date__lte=end).exclude(avg_watch_time_ms=None)
    if account:
        qs = qs.filter(social_account=account)
    rows = list(qs.order_by("-avg_watch_time_ms")[:20])
    avg = (sum(r.avg_watch_time_ms for r in rows) / len(rows) / 1000) if rows else None
    skips = [r.skip_rate for r in rows if r.skip_rate is not None]
    return {"rows": rows, "avg_watch_s": round(avg, 1) if avg is not None else None,
            "avg_skip": round(sum(skips) / len(skips), 1) if skips else None}


def media_actions(company, start, end, account=None):
    from .models import MediaInsight

    qs = MediaInsight.objects.filter(company=company, posted_at__date__gte=start, posted_at__date__lte=end)
    if account:
        qs = qs.filter(social_account=account)
    totals, visits, follows = {}, 0, 0
    top = []
    for m in qs.only("profile_actions", "profile_visits", "follows", "caption", "permalink", "posted_at"):
        visits += m.profile_visits or 0
        follows += m.follows or 0
        for k, v in (m.profile_actions or {}).items():
            totals[k] = totals.get(k, 0) + v
        if m.follows or m.profile_visits:
            top.append(m)
    top.sort(key=lambda m: ((m.follows or 0), (m.profile_visits or 0)), reverse=True)
    return {"visits": visits, "follows": follows, "top": top[:10],
            "actions": sorted(((ACTION_LABELS.get(k, k), v) for k, v in totals.items()), key=lambda x: -x[1])}


def audience(company, account=None):
    from .models import AudienceSnapshot

    if account is None:
        from apps.social_accounts.models import SocialAccount

        account = SocialAccount.objects.filter(company=company).order_by("pk").first()
    if account is None:
        return None
    snaps = {(s.metric, s.breakdown): s for s in AudienceSnapshot.objects.filter(social_account=account)}
    out = {"account": account, "synced_at": max((s.synced_at for s in snaps.values()), default=None), "groups": []}
    for metric, mlabel in AudienceSnapshot.METRICS:
        blocks = []
        for bd, blabel in AudienceSnapshot.BREAKDOWNS:
            s = snaps.get((metric, bd))
            items = s.top(8) if s else []
            if bd == "gender":
                names = {"F": "Mulheres", "M": "Homens", "U": "Não informado"}
                items = [{**i, "label": names.get(i["label"], i["label"])} for i in items]
            blocks.append({"label": blabel, "items": items, "error": s.error if s else ""})
        out["groups"].append({"label": mlabel, "blocks": blocks})
    return out
