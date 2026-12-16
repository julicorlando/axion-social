from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.analytics import selectors
from apps.artificial_intelligence.models import AIUsage
from apps.campaigns.models import Campaign
from apps.companies.mixins import company_required
from apps.publications.models import Publication, PublicationStatus
from apps.social_accounts.models import SocialAccount


@company_required()
def home(request):
    company = request.company
    key, start, end = selectors.resolve_period(request, company.timezone)
    acc_id = request.GET.get("conta")
    account = SocialAccount.objects.filter(company=company, pk=acc_id).first() if acc_id and acc_id.isdigit() else None
    camp_id = request.GET.get("campanha")
    pubs = Publication.objects.filter(company=company)
    if account:
        pubs = pubs.filter(social_account=account)
    if camp_id and camp_id.isdigit():
        pubs = pubs.filter(campaign_id=camp_id)
    counts = pubs.aggregate(
        published=Count("id", filter=Q(status=PublicationStatus.PUBLICADO, published_at__date__gte=start,
                                       published_at__date__lte=end)),
        scheduled=Count("id", filter=Q(status=PublicationStatus.AGENDADO)),
        failed=Count("id", filter=Q(status=PublicationStatus.FALHOU)),
        awaiting=Count("id", filter=Q(status=PublicationStatus.AGUARDANDO_APROVACAO)),
    )
    accounts = SocialAccount.objects.filter(company=company)
    followers = accounts.filter(followers_count__isnull=False).aggregate(t=Sum("followers_count"))["t"]
    month_start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    ai_used = AIUsage.objects.filter(company=company, created_at__gte=month_start, success=True).count()
    ctx = {
        "period_key": key, "periods": selectors.PERIODS, "start": start, "end": end, "accounts": accounts,
        "account": account, "campaigns": Campaign.objects.filter(company=company),
        "counts": counts, "followers": followers,
        "summary": selectors.account_summary(company, start, end, account),
        "series": selectors.daily_series(company, start, end, account),
        "media": selectors.media_breakdown(company, start, end, company.timezone, account),
        "monthly": selectors.monthly_comparison(company),
        "active_campaigns": Campaign.objects.filter(company=company, status="ATIVA").count(),
        "upcoming": pubs.filter(status=PublicationStatus.AGENDADO, scheduled_at__gte=timezone.now())
                        .order_by("scheduled_at").select_related("social_account")[:6],
        "awaiting": pubs.filter(status=PublicationStatus.AGUARDANDO_APROVACAO)[:5],
        "distribution": list(pubs.values("post_type").annotate(n=Count("id")).order_by("-n")),
        "ai_used": ai_used, "ai_limit": company.plan.ai_monthly_credits if company.plan else None,
        "has_accounts": accounts.exists(),
        "no_insights": [a for a in accounts.filter(status=SocialAccount.STATUS_CONNECTED)
                        if not a.has_scope("instagram_business_manage_insights", "instagram_manage_insights")],
    }
    return render(request, "dashboard/home.html", ctx)


def root(request):
    return redirect("dashboard:home" if request.user.is_authenticated else "core:landing")
