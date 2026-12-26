from django.contrib import messages
from django.db.models import F
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.media_library.models import MediaAsset
from apps.publications import services as pub_services
from apps.publications.models import Publication, PublicationStatus
from apps.social_accounts.models import SocialAccount

from . import besttime, competitors, report
from .forms import BioLinkForm, BioPageForm, IntegrationSettingsForm, PlanForm, ReelForm, ReportSettingsForm
from .models import ApprovalLink, BioClick, BioLink, BioPage, Competitor, IntegrationEvent, IntegrationSettings, ReportSettings


# ------------------------------------------------------------- melhor horário
@company_required("analytics.view")
def best_time(request):
    data = besttime.analyze(request.company)
    return render(request, "growth/best_time.html", {"d": data, "hours": range(24),
                                                     "rows": list(zip(data["weekdays"], data["grid"],
                                                                      strict=False))})


# ------------------------------------------------------------- planejamento
@company_required("ai.use")
def plan(request):
    from .tasks import monthly_plan_task

    form = PlanForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        monthly_plan_task.delay(request.company.pk, request.user.pk, form.cleaned_data["goal"],
                                form.cleaned_data["per_week"], form.cleaned_data["niche"])
        log_action("ai.monthly_plan_posts", request=request)
        messages.success(request, "Planejamento em produção. Você será notificado quando as publicações com arte "
                                  "estiverem na fila de aprovação (pode levar alguns minutos).")
        return redirect("growth:plan")
    recent = Publication.objects.filter(company=request.company, title__startswith="[Plano]").order_by(
        "scheduled_at")[:40]
    return render(request, "growth/plan.html", {"form": form, "recent": recent})


# ------------------------------------------------------------- ApPlanner
@company_required("api.manage")
def integration(request):
    cfg, _ = IntegrationSettings.objects.get_or_create(company=request.company)
    form = IntegrationSettingsForm(request.POST or None, instance=cfg)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Integração salva.")
        return redirect("growth:integration")
    return render(request, "growth/integration.html", {
        "form": form, "events": IntegrationEvent.objects.filter(company=request.company).select_related(
            "publication")[:30],
        "endpoint": request.build_absolute_uri(reverse("growth-api:applanner_event")),
    })


# ------------------------------------------------------------- link na bio
def _bio_slug(base):
    base = slugify(base)[:40] or "minha-marca"
    slug, i = base, 2
    while BioPage.objects.filter(slug=slug).exists():
        slug, i = f"{base}-{i}", i + 1
    return slug


def _bio_page(company, account):
    """Página de links da conta do Instagram escolhida (uma por conta)."""
    page = BioPage.objects.filter(company=company, social_account=account).first()
    if page is None and account is not None:
        # Página antiga, criada antes do seletor de contas: passa a ser desta conta.
        page = BioPage.objects.filter(company=company, social_account__isnull=True).first()
        if page is not None:
            page.social_account = account
            page.save(update_fields=["social_account"])
    if page is None:
        title = (account.name or account.username) if account else company.trade_name
        page = BioPage.objects.create(company=company, social_account=account,
                                      slug=_bio_slug(account.username if account else company.trade_name),
                                      title=title[:80], button_color=company.primary_color or "#7C3AED")
    return page


@company_required("publication.create")
def bio(request):
    company = request.company
    accounts = list(SocialAccount.objects.filter(company=company).order_by("pk"))
    wanted = request.GET.get("conta") or request.POST.get("conta") or request.session.get("bio_conta")
    account = next((a for a in accounts if str(a.pk) == str(wanted)), None) or next(
        (a for a in accounts if a.status == SocialAccount.STATUS_CONNECTED), None) or (accounts[0] if accounts else None)
    if account:
        request.session["bio_conta"] = account.pk
    page = _bio_page(company, account)
    back = reverse("growth:bio") + (f"?conta={account.pk}" if account else "")
    page_form = BioPageForm(request.POST if request.POST.get("form") == "page" else None, instance=page)
    link_form = BioLinkForm(request.POST if request.POST.get("form") == "link" else None)
    if request.method == "POST":
        if request.POST.get("form") == "page" and page_form.is_valid():
            page_form.save()
            messages.success(request, "Página atualizada.")
            return redirect(back)
        if request.POST.get("form") == "link" and link_form.is_valid():
            link = link_form.save(commit=False)
            link.page = page
            link.position = page.links.count()
            link.save()
            messages.success(request, "Link adicionado.")
            return redirect(back)
        if pk := request.POST.get("delete"):
            BioLink.objects.filter(page=page, pk=pk).delete()
            return redirect(back)
        if pk := request.POST.get("toggle"):
            link = get_object_or_404(BioLink, page=page, pk=pk)
            link.active = not link.active
            link.save(update_fields=["active"])
            return redirect(back)
        if (pk := request.POST.get("move")) and (direction := request.POST.get("dir")):
            links = list(page.links.all())
            idx = next((i for i, x in enumerate(links) if str(x.pk) == pk), None)
            j = idx + (-1 if direction == "up" else 1) if idx is not None else None
            if j is not None and 0 <= j < len(links):
                links[idx], links[j] = links[j], links[idx]
                for pos, x in enumerate(links):
                    BioLink.objects.filter(pk=x.pk).update(position=pos)
            return redirect(back)
    since = timezone.now() - timezone.timedelta(days=30)
    clicks_30 = BioClick.objects.filter(link__page=page, created_at__gte=since).count()
    return render(request, "growth/bio.html", {
        "page": page, "page_form": page_form, "link_form": link_form, "links": page.links.all(),
        "accounts": accounts, "account": account,
        "clicks_30": clicks_30, "public_url": request.build_absolute_uri(reverse("bio_public", args=[page.slug])),
    })


def bio_public(request, slug):
    page = get_object_or_404(BioPage, slug=slug, active=True)
    BioPage.objects.filter(pk=page.pk).update(views=F("views") + 1)
    return render(request, "growth/bio_public.html", {
        "page": page, "company": page.company, "links": page.links.filter(active=True),
        "account": page.social_account or page.company.social_accounts.filter(status="CONECTADA").first()})


def bio_click(request, slug, pk):
    link = get_object_or_404(BioLink, pk=pk, page__slug=slug, page__active=True, active=True)
    BioLink.objects.filter(pk=link.pk).update(clicks=F("clicks") + 1)
    ref = (request.META.get("HTTP_REFERER") or "")[:60]
    BioClick.objects.create(link=link, referrer=ref)
    return redirect(link.url)


# ------------------------------------------------------------- aprovação por link
DECISION_LABELS = {"APROVADO": "aprovada", "ALTERACAO": "alterações pedidas", "REPROVADO": "reprovada"}

@company_required("publication.create")
@require_POST
def approval_link_create(request, uuid):
    pub = get_object_or_404(Publication, uuid=uuid, company=request.company)
    if pub.status != PublicationStatus.AGUARDANDO_APROVACAO:
        try:
            pub_services.submit_for_approval(pub, request.user)
        except pub_services.PublicationError as exc:
            messages.error(request, str(exc))
            return redirect("publications:detail", uuid=pub.uuid)
    link = ApprovalLink.objects.create(publication=pub, created_by=request.user, expires_at=None)
    url = request.build_absolute_uri(reverse("approval_public", args=[link.token]))
    pub_services.record(pub, "link_aprovacao", request.user, message="Link de aprovação gerado")
    messages.success(request, "Link de aprovação gerado. Copie e envie ao cliente.")
    request.session["approval_link"] = url
    return redirect("publications:detail", uuid=pub.uuid)


def approval_public(request, token):
    link = ApprovalLink.objects.select_related("publication__company").filter(token=token).first()
    if link is None:
        raise Http404
    pub = link.publication
    done = None
    if request.method == "POST" and link.is_valid and pub.status == PublicationStatus.AGUARDANDO_APROVACAO:
        decision = request.POST.get("decision")
        name = request.POST.get("name", "").strip()[:100] or "Cliente"
        comment = request.POST.get("comment", "").strip()[:1000]
        if decision in ("APROVADO", "ALTERACAO", "REPROVADO"):
            if decision != "APROVADO" and not comment:
                messages.error(request, "Descreva o que precisa mudar.")
            else:
                pub_services.decide(pub, None, decision, f"{name} (link): {comment}".strip(": "))
                link.used_at = timezone.now()
                link.decision = decision
                link.reviewer_name = name
                link.save(update_fields=["used_at", "decision", "reviewer_name"])
                from apps.notifications.services import notify_company

                notify_company(pub.company, f"{name} respondeu a aprovação",
                               f"“{pub.title}”: {DECISION_LABELS[decision]}.",
                               level="success" if decision == "APROVADO" else "warning",
                               link=reverse("publications:detail", args=[pub.uuid]))
                done = decision
    return render(request, "growth/approval_public.html", {
        "link": link, "pub": pub, "company": pub.company, "media": pub.ordered_media(), "done": done,
        "can_decide": link.is_valid and pub.status == PublicationStatus.AGUARDANDO_APROVACAO and not done,
    })


# ------------------------------------------------------------- relatório PDF
@company_required("analytics.view")
def monthly_report(request):
    cfg, _ = ReportSettings.objects.get_or_create(company=request.company)
    form = ReportSettingsForm(request.POST if request.POST.get("form") == "cfg" else None, instance=cfg)
    start, end = report.previous_month()
    if (m := request.GET.get("mes") or request.POST.get("mes")) and len(m) == 7:
        from calendar import monthrange
        from datetime import date

        try:
            y, mo = int(m[:4]), int(m[5:])
            start, end = date(y, mo, 1), date(y, mo, monthrange(y, mo)[1])
        except ValueError:
            pass
    if request.method == "POST":
        if request.POST.get("form") == "cfg" and form.is_valid():
            form.save()
            messages.success(request, "Configuração do relatório salva.")
            return redirect("growth:report")
        if request.POST.get("form") == "send":
            try:
                n = report.send_report(request.company, start, end)
                messages.success(request, f"Relatório enviado para {n} destinatário(s).")
            except Exception as exc:  # noqa: BLE001 — erro de SMTP/configuração vai para a tela
                messages.error(request, f"Não foi possível enviar: {exc}")
            return redirect("growth:report")
    if request.GET.get("baixar"):
        pdf = report.build_pdf(request.company, start, end)
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="relatorio-{request.company.slug}-{start:%Y-%m}.pdf"'
        return resp
    today = timezone.localdate()
    months = []
    y, mo = today.year, today.month
    for _ in range(12):
        months.append(f"{y}-{mo:02d}")
        y, mo = (y, mo - 1) if mo > 1 else (y - 1, 12)
    return render(request, "growth/report.html", {"form": form, "cfg": cfg, "start": start, "end": end,
                                                  "months": months, "current": f"{start:%Y-%m}"})


# ------------------------------------------------------------- concorrentes
@company_required("analytics.view")
def competitor_list(request):
    company = request.company
    if request.method == "POST":
        if pk := request.POST.get("delete"):
            Competitor.objects.filter(company=company, pk=pk).delete()
            return redirect("growth:competitors")
        if pk := request.POST.get("set_account"):
            acc = request.POST.get("social_account") or 0
            Competitor.objects.filter(company=company, pk=pk).update(
                social_account=SocialAccount.objects.filter(company=company, pk=acc).first())
            return redirect("growth:competitors")
        if request.POST.get("refresh"):
            n = competitors.refresh_all(company)
            messages.success(request, f"{n} perfil(is) atualizado(s).")
            return redirect("growth:competitors")
        username = request.POST.get("username", "").strip().lstrip("@").lower()
        if username:
            if len(username) > 30 or not username.isascii() or not all(ch.isalnum() or ch in "._" for ch in username):
                messages.error(request, "Informe um @ profissional válido.")
                return redirect("growth:competitors")
            if (Competitor.objects.filter(company=company).count() >= 10 and
                    not Competitor.objects.filter(company=company, username=username).exists()):
                messages.error(request, "Limite de 10 concorrentes.")
            else:
                comp, _ = Competitor.objects.get_or_create(company=company, username=username)
                acc = request.POST.get("social_account")
                if acc is not None:
                    comp.social_account = SocialAccount.objects.filter(company=company, pk=acc or 0).first()
                    comp.save(update_fields=["social_account"])
                try:
                    competitors.fetch(comp)
                    messages.success(request, f"@{username} adicionado.")
                except competitors.CompetitorError as exc:
                    messages.error(request, f"@{username}: {exc}")
        return redirect("growth:competitors")
    items = list(Competitor.objects.filter(company=company).prefetch_related("snapshots"))
    try:
        own = competitors.own_snapshot(company)
    except competitors.CompetitorError:
        own = None
    rows = [(c, c.latest) for c in items]
    accounts = list(SocialAccount.objects.filter(company=company).order_by("username"))
    return render(request, "growth/competitors.html", {"rows": rows, "own": own, "accounts": accounts,
                                                       "own_username": own.competitor.username if own else ""})


# ------------------------------------------------------------- Reels
@company_required("media.manage")
def reels_tool(request):
    from .tasks import make_reel_task

    videos = MediaAsset.objects.filter(company=request.company, kind=MediaAsset.KIND_VIDEO,
                                       deleted_at=None).order_by("-pk")
    form = ReelForm(request.POST or None, initial={"asset": request.GET.get("video")})
    selected = videos.filter(pk=request.GET.get("video") or request.POST.get("asset") or 0).first()
    if request.method == "POST" and form.is_valid():
        asset = get_object_or_404(videos, pk=form.cleaned_data["asset"])
        opts = {k: form.cleaned_data[k] for k in ("start", "end", "title", "cover_at")}
        opts["subtitles"] = form.cleaned_data["subtitles"]
        make_reel_task.delay(asset.pk, request.user.pk, opts)
        messages.success(request, "Editando o Reels… você será notificado quando o vídeo e a capa estiverem prontos.")
        return redirect("growth:reels")
    return render(request, "growth/reels.html", {"form": form, "videos": videos[:60], "selected": selected})




# ------------------------------------------------------------- análise de perfil (prospecção)
@company_required("analytics.view")
def audit_list(request):
    from django.db import IntegrityError, transaction

    from .models import ProfileAudit
    from .tasks import wake_audits

    if request.method == "POST":
        if pk := request.POST.get("delete"):
            ProfileAudit.objects.filter(company=request.company, pk=pk).delete()
            return redirect("growth:audits")
        username = request.POST.get("username", "").strip().lstrip("@").split("/")[-1].split("?")[0].lower()
        if "instagram.com" in request.POST.get("username", ""):
            parts = [x for x in request.POST["username"].split("/") if x and "instagram.com" not in x and ":" not in x]
            username = (parts[0] if parts else "").lower()
        username = username.strip().lstrip("@").lower()
        if not username or len(username) > 30 or not username.isascii() or not all(c.isalnum() or c in "._" for c in username):
            messages.error(request, "Informe um @ válido.")
            return redirect("growth:audits")
        try:
            with transaction.atomic():
                audit = ProfileAudit.objects.create(company=request.company, created_by=request.user,
                    username=username, niche=request.POST.get("niche", "")[:120],
                    goal=request.POST.get("goal", "")[:300])
        except IntegrityError:
            return _existing_audit(request, username)
        transaction.on_commit(wake_audits)
        log_action("growth.profile_audit", request=request, obj=audit)
        return redirect("growth:audit_detail", pk=audit.pk)
    from django.core.paginator import Paginator
    from django.db.models import Q

    q = request.GET.get("q", "").strip()[:150]
    term = q.lstrip("@").strip()
    # A Meta pode devolver a mesma resposta para contas pessoais e inexistentes.
    audits = ProfileAudit.objects.filter(company=request.company).exclude(
        profile={}, status=ProfileAudit.STATUS_ERROR
    ).order_by("-created_at", "-pk")
    if term:
        audits = audits.filter(Q(username__icontains=term) | Q(profile__name__icontains=term))
    page = Paginator(audits, 10).get_page(request.GET.get("page"))
    return render(request, "growth/audits.html", {"audits": page, "q": q,
        "refresh": any(a.status == ProfileAudit.STATUS_PENDING for a in page)})


def _existing_audit(request, username):
    from .models import ProfileAudit
    current = ProfileAudit.objects.filter(company=request.company, username__iexact=username,
                                          status__in=["PROCESSANDO", "PAUSADA"]).first()
    if not current:
        raise
    messages.info(request, "Este perfil já tem uma análise em andamento ou pausada.")
    return redirect("growth:audit_detail", pk=current.pk)


@company_required("analytics.view")
def audit_detail(request, pk):
    from .models import ProfileAudit

    audit = get_object_or_404(ProfileAudit, pk=pk, company=request.company)
    if request.method == "POST":
        from django.db import IntegrityError, transaction

        from .tasks import wake_audits

        action = "redo" if request.POST.get("rerun_ai") else request.POST.get("action")
        try:
            with transaction.atomic():
                audit = get_object_or_404(ProfileAudit.objects.select_for_update(), pk=pk, company=request.company)
                now = timezone.now()
                if action == "reanalyze":
                    if audit.status in ("PROCESSANDO", "PAUSADA"):
                        messages.info(request, "Este perfil já tem uma análise em andamento ou pausada.")
                        return redirect("growth:audit_detail", pk=audit.pk)
                    # A nova execução parte sem cache e não altera o diagnóstico anterior.
                    fresh = ProfileAudit.objects.create(
                        company=request.company, created_by=request.user, username=audit.username,
                        niche=audit.niche, goal=audit.goal,
                    )
                    transaction.on_commit(wake_audits)
                    log_action("growth.profile_audit", request=request, obj=fresh)
                    messages.success(request, "Reanálise solicitada. Os dados serão consultados novamente na Meta.")
                    return redirect("growth:audit_detail", pk=fresh.pk)
                if ((action == "pause" and audit.status == "PROCESSANDO") or
                        (action == "cancel" and audit.status in ("PROCESSANDO", "PAUSADA"))):
                    if audit.status == "PROCESSANDO":
                        audit.elapsed_seconds += max(0, int((now - audit.queued_at).total_seconds()))
                        if audit.audit_started:
                            audit.audit_attempts = max(0, audit.audit_attempts - 1)
                    audit.status = "PAUSADA" if action == "pause" else "CANCELADA"
                    audit.audit_started = None
                    audit.finished_at = now if action == "cancel" else None
                    audit.save()
                elif ((action == "resume" and audit.status == "PAUSADA") or
                      (action == "redo" and audit.status in ("ERRO", "PRONTO", "CANCELADA"))):
                    if action == "redo":
                        audit.elapsed_seconds = audit.audit_attempts = 0
                    audit.queued_at = now
                    audit.audit_started = audit.finished_at = None
                    audit.status = "PROCESSANDO"
                    audit.error = audit.ai_error = ""
                    audit.save()
                    transaction.on_commit(wake_audits)
        except IntegrityError:
            return _existing_audit(request, audit.username)
        return redirect("growth:audit_detail", pk=audit.pk)
    if fmt := request.GET.get("pdf"):
        from .audit_pdf import build

        pdf = build(audit, include_pitch=fmt == "completo")
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="diagnostico-{audit.username}.pdf"'
        return resp
    import re as _re

    pitch = ""
    if audit.ai_text:
        parts = _re.split(r"(?im)^#+\s*como abordar[^\n]*\n", audit.ai_text, maxsplit=1)
        pitch = parts[1] if len(parts) > 1 else ""
        body = parts[0]
    else:
        body = ""
    sev_order = {"alta": 0, "media": 1, "ok": 2}
    findings = sorted(audit.findings or [], key=lambda f: sev_order.get(f["severity"], 1))
    previous = ProfileAudit.objects.filter(
        company=request.company, username__iexact=audit.username, status=ProfileAudit.STATUS_DONE,
        created_at__lt=audit.created_at,
    ).order_by("-created_at", "-pk").first()
    from .strategy import comparison

    return render(request, "growth/audit_detail.html", {
        "a": audit, "m": audit.metrics or {}, "p": audit.profile or {}, "findings": findings, "body": body,
        "pitch": pitch, "high": sum(1 for f in findings if f["severity"] == "alta"),
        "previous": previous, "comparisons": comparison(audit, previous),
        "processing": audit.status == ProfileAudit.STATUS_PENDING})
