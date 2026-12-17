"""Central de estratégia: apenas métricas registradas e operações internas."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from statistics import mean
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.html import escape
from django.views.decorators.http import require_POST
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from apps.analytics.models import AccountInsightSnapshot, MediaInsight
from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.companies.roles import user_can
from apps.instagram.models import WebhookEvent
from apps.publications.models import Publication
from apps.social_accounts.models import SocialAccount

from . import besttime
from .models import Competitor, MonthlyGoal, ProfileAudit, ProfileOpportunity


def comparison(current, previous):
    rows = []
    if previous:
        for key, label in (("followers", "Seguidores"), ("per_week", "Posts/semana"),
                           ("engagement_rate", "Engajamento (%)"), ("captions_with_cta_pct", "Legendas com CTA (%)")):
            old, new = previous.metrics.get(key), current.metrics.get(key)
            if isinstance(old, (int, float)) and isinstance(new, (int, float)):
                rows.append((label, old, new, round(new - old, 2)))
        if current.score is not None and previous.score is not None:
            rows.append(("Nota", previous.score, current.score, current.score - previous.score))
    return rows


def performance(account, now):
    since, earlier = now - timedelta(days=30), now - timedelta(days=60)
    recent = list(MediaInsight.objects.filter(social_account=account, company=account.company,
                                               posted_at__gte=since, posted_at__lte=now))
    previous = list(MediaInsight.objects.filter(social_account=account, company=account.company,
                                                 posted_at__gte=earlier, posted_at__lt=since))
    ranked = sorted((m for m in recent if m.engagement is not None), key=lambda m: m.engagement, reverse=True)
    formats = defaultdict(list)
    for item in ranked:
        formats[item.media_product_type or item.media_type or "Outro"].append(item.engagement)
    stats = sorted(((k, len(v), round(mean(v), 1)) for k, v in formats.items()), key=lambda x: x[2], reverse=True)
    a = [m.engagement for m in recent if m.engagement is not None]
    b = [m.engagement for m in previous if m.engagement is not None]
    change = round((mean(a) / mean(b) - 1) * 100, 1) if len(a) >= 3 and len(b) >= 3 and mean(b) else None
    return ranked, stats, change


@company_required("analytics.view")
def dashboard(request):
    company = request.company
    tz = ZoneInfo(company.timezone)
    now = timezone.now()
    month = now.astimezone(tz).date().replace(day=1)
    accounts = SocialAccount.objects.filter(company=company)
    aid = request.GET.get("account", "")
    account = accounts.filter(pk=aid).first() if aid.isdigit() else accounts.first()
    ctx = {"accounts": accounts, "account": account, "month": month, "can_edit": user_can(request, "publication.schedule")}
    if account:
        ranking, formats, change = performance(account, now)
        snaps = AccountInsightSnapshot.objects.filter(company=company, social_account=account,
                                                       followers_count__isnull=False, date__gte=month)
        first, last = snaps.order_by("date").first(), snaps.order_by("-date").first()
        goal = MonthlyGoal.objects.filter(social_account=account, month=month).first()
        month_start = now.astimezone(tz).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        posts = MediaInsight.objects.filter(company=company, social_account=account,
                                            posted_at__gte=month_start,
                                            posted_at__lte=now).count()
        scheduled = Publication.objects.filter(company=company, social_account=account, scheduled_at__gt=now).exclude(
            status__in=["CANCELADO", "FALHOU", "PUBLICADO"])
        with timezone.override(tz):
            slots = [timezone.localtime(t) for t in besttime.next_slots(company, 8, account=account,
                         exclude=list(scheduled.values_list("scheduled_at", flat=True)))]
        ctx.update(ranking=ranking[:10], formats=formats, change=change, goal=goal,
                   followers=last.followers_count if last else None,
                   growth=(last.followers_count-first.followers_count) if first and last and first.pk != last.pk else None,
                   posts=posts, slots=slots, reel_ranking=[m for m in ranking if m.media_product_type == "REELS"][:10])
    # Instantâneos existentes de Business Discovery; não executa consultas em massa ao abrir o painel.
    trends = []
    for competitor in Competitor.objects.filter(company=company).prefetch_related("snapshots"):
        snapshots = list(competitor.snapshots.all())[:2]
        if snapshots:
            recent = snapshots[0]
            previous = snapshots[1] if len(snapshots) > 1 else None
            delta = None
            if previous and recent.followers is not None and previous.followers is not None:
                delta = recent.followers - previous.followers
            trends.append((competitor, recent, delta))
    ctx["trends"] = trends
    return render(request, "growth/strategy.html", ctx)


@company_required("publication.schedule")
@require_POST
def save_goal(request):
    aid = request.POST.get("account", "")
    account = get_object_or_404(SocialAccount, company=request.company, pk=aid if aid.isdigit() else 0)
    month = timezone.now().astimezone(ZoneInfo(request.company.timezone)).date().replace(day=1)
    try:
        followers, posts = int(request.POST.get("followers", "0")), int(request.POST.get("posts", "0"))
        if not (0 <= followers <= 2_000_000_000 and 0 <= posts <= 10000):
            raise ValueError
    except ValueError:
        messages.error(request, "Informe metas numéricas válidas.")
    else:
        MonthlyGoal.objects.update_or_create(social_account=account, month=month,
                                             defaults={"followers_target": followers, "posts_target": posts})
        messages.success(request, "Metas do mês atualizadas.")
    from django.urls import reverse

    return redirect(reverse("growth:strategy") + f"?account={account.pk}")


@company_required("publication.create")
def opportunities(request):
    audits = ProfileAudit.objects.filter(company=request.company, status=ProfileAudit.STATUS_DONE)
    if request.method == "POST":
        aid = request.POST.get("audit", "")
        audit = get_object_or_404(audits, pk=aid if aid.isdigit() else 0)
        stage = request.POST.get("stage")
        if stage not in dict(ProfileOpportunity.STAGES):
            messages.error(request, "Etapa inválida.")
            return redirect("growth:opportunities")
        try:
            raw = request.POST.get("value", "").strip().replace(",", ".")
            value = Decimal(raw) if raw else None
            if value is not None and (not value.is_finite() or not 0 <= value < Decimal("10000000000") or
                                      value.as_tuple().exponent < -2):
                raise InvalidOperation
        except InvalidOperation:
            messages.error(request, "Valor de proposta inválido.")
            return redirect("growth:opportunities")
        item, _ = ProfileOpportunity.objects.update_or_create(audit=audit, defaults={
            "stage": stage, "value": value, "proposal": request.POST.get("proposal", "")[:5000]})
        log_action("growth.opportunity", request=request, obj=item)
        return redirect("growth:opportunities")
    items = ProfileOpportunity.objects.filter(audit__company=request.company).select_related("audit")
    columns = [(key, label, [i for i in items if i.stage == key]) for key, label in ProfileOpportunity.STAGES]
    return render(request, "growth/opportunities.html", {"audits": audits[:100], "columns": columns, "items": items})


@company_required("publication.create")
def proposal_pdf(request, pk):
    item = get_object_or_404(ProfileOpportunity, pk=pk, audit__company=request.company)
    buf = BytesIO()
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(buf, title="Proposta comercial")
    body = [Paragraph("Proposta comercial", styles["Title"]),
            Paragraph(escape(request.company.trade_name), styles["Heading2"]),
            Paragraph("Perfil: @" + escape(item.audit.username), styles["Normal"]), Spacer(1, 12)]
    if item.value is not None:
        body.append(Paragraph(f"Investimento: R$ {item.value:.2f}", styles["Heading2"]))
    for line in item.proposal.splitlines():
        if line.strip():
            body.append(Paragraph(escape(line), styles["Normal"]))
    doc.build(body)
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="proposta-{item.pk}.pdf"'
    return response


@company_required("inbox.view")
def mentions(request):
    # O webhook existente já persiste eventos assinados e vinculados à conta.
    # Não inferir menções antigas nem consultar dados que não estejam autorizados.
    events = WebhookEvent.objects.filter(company=request.company, social_account__company=request.company,
                                        field="mentions").select_related("social_account")[:100]
    rows = []
    for event in events:
        for entry in event.payload.get("entry", []):
            if str(entry.get("id")) != event.entry_id:
                continue
            for change in entry.get("changes", []):
                if change.get("field") == "mentions":
                    value = change.get("value") or {}
                    rows.append((event, value.get("media_id"), value.get("comment_id")))
    return render(request, "growth/mentions.html", {"rows": rows})
