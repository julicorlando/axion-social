from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.campaigns.models import Campaign
from apps.companies.mixins import company_required
from apps.companies.roles import user_can
from apps.publications.models import RESCHEDULABLE_STATUSES, STATUS_COLORS, Publication, PublicationStatus
from apps.publications.selectors import restrict_to_accounts
from apps.social_accounts.models import SocialAccount

from .holidays import brazilian_dates


@company_required("publication.view")
def calendar_page(request):
    return render(request, "calendar_editorial/calendar.html", {
        "campaigns": Campaign.objects.filter(company=request.company),
        "accounts": SocialAccount.objects.filter(company=request.company),
        "members": request.company.memberships.filter(is_active=True).select_related("user"),
        "legend": [(label, STATUS_COLORS[value]) for value, label in PublicationStatus.choices],
        "statuses": PublicationStatus.choices,
        "can_edit": user_can(request, "publication.schedule"),
    })


def _parse(v, tz):
    if not v:
        return None
    dt = parse_datetime(v.replace(" ", "+"))
    if dt is None:
        try:
            dt = datetime.fromisoformat(v[:10])
        except ValueError:
            return None
    if timezone.is_naive(dt):
        dt = dt.replace(tzinfo=ZoneInfo(tz))
    return dt


@company_required("publication.view")
def events(request):
    tz = request.company.timezone
    start, end = _parse(request.GET.get("start"), tz), _parse(request.GET.get("end"), tz)
    qs = restrict_to_accounts(request, Publication.objects.filter(company=request.company, scheduled_at__isnull=False))
    if start:
        qs = qs.filter(scheduled_at__gte=start)
    if end:
        qs = qs.filter(scheduled_at__lt=end)
    for param, field in (("campanha", "campaign_id"), ("conta", "social_account_id"), ("responsavel", "responsible_id"),
                         ("status", "status")):
        if v := request.GET.get(param):
            qs = qs.filter(**{field: v})
    if request.membership and request.membership.role == "CLIENTE" and not request.user.is_master:
        qs = qs.exclude(status=PublicationStatus.RASCUNHO)
    can_edit = user_can(request, "publication.schedule")
    data, busy_days = [], set()
    for p in qs.select_related("campaign").prefetch_related("media_items__asset"):
        first = next(iter(p.media_items.all()), None)
        local = p.local_scheduled()
        busy_days.add(local.date())
        data.append({
            "id": str(p.uuid), "title": p.title, "start": local.replace(tzinfo=None).isoformat(),
            "url": reverse("publications:detail", args=[p.uuid]),
            "backgroundColor": STATUS_COLORS.get(p.status),
            "borderColor": p.campaign.color if p.campaign else STATUS_COLORS.get(p.status),
            "editable": can_edit and p.status in RESCHEDULABLE_STATUSES,
            "extendedProps": {
                "status": p.get_status_display(), "type": p.get_post_type_display(),
                "thumb": reverse("media_library:file", args=[first.asset.uuid, "thumb"]) if first else "",
                "reschedule": reverse("publications:reschedule", args=[p.uuid]),
            },
        })
    s = (start.date() if start else date.today().replace(day=1))
    e = (end.date() if end else s + timedelta(days=42))
    if request.GET.get("datas", "1") == "1":
        for y in {s.year, e.year}:
            for d, name, kind in brazilian_dates(y):
                if s <= d < e:
                    data.append({"title": name, "start": d.isoformat(), "allDay": True, "display": "block",
                                 "classNames": [f"fc-data-{kind}"], "editable": False,
                                 "backgroundColor": "#FEF3C7" if kind != "feriado" else "#FEE2E2",
                                 "textColor": "#92400E" if kind != "feriado" else "#991B1B", "borderColor": "transparent",
                                 "extendedProps": {"holiday": True, "kind": kind}})
    if request.GET.get("vazios") == "1":
        d = s
        today = date.today()
        while d < e:
            if d >= today and d not in busy_days:
                data.append({"start": d.isoformat(), "display": "background", "backgroundColor": "#FDE68A55",
                             "extendedProps": {"empty": True}})
            d += timedelta(days=1)
    return JsonResponse(data, safe=False)
