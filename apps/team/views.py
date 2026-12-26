import re
from urllib.parse import quote

from django.contrib import messages
from django.core.mail import send_mail
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.companies.roles import user_can
from apps.media_library.models import MediaAsset

from . import brain, health, pipeline, sales
from .forms import BriefForm, CampaignForm, TextsForm
from .models import AGENTS, CampaignPiece, TeamCampaign
from .tasks import dispatch, package_task, piece_task, sales_prepare_task, spy_task

K, ST = CampaignPiece.Kind, CampaignPiece.Status


def _agent_status(company, brief, campaigns):
    last = campaigns[0] if campaigns else None
    pieces = list(last.pieces.all()) if last else []
    by_agent = {}
    for p in pieces:
        by_agent.setdefault(CampaignPiece.AGENT.get(p.kind), []).append(p)
    status = {"diretor": "pronto" if brief.complete else ("andamento" if brief.answered else "parado")}
    if last:
        status["espiao"] = "pronto" if last.champions else ("andamento" if last.stage == "espiao" else "parado")
        status["estrategista"] = "pronto" if last.strategy else "parado"
        status["copywriter"] = "pronto" if last.texts else ("andamento" if last.hooks else "parado")
    for agent, ps in by_agent.items():
        if any(p.status == ST.GERANDO for p in ps):
            status[agent] = "andamento"
        elif ps and all(p.status in (ST.PRONTO, ST.APROVADO) for p in ps):
            status[agent] = "pronto"
        elif any(p.status == ST.ERRO for p in ps):
            status[agent] = "erro"
    return status


@company_required("ai.use")
def home(request):
    company = request.company
    brief = brain.general_brief(company)
    campaigns = list(TeamCampaign.objects.filter(company=company).prefetch_related("pieces")[:20])
    status = _agent_status(company, brief, campaigns)
    agents = [{"key": k, "name": n, "icon": i, "desc": d, "status": status.get(k, "parado")} for k, n, i, d in AGENTS]
    return render(request, "team/home.html", {"brief": brief, "campaigns": campaigns, "agents": agents,
                                              "health": [c for c in health.checks(company) if not c["ok"]][:4]})


def _accounts(company):
    from apps.social_accounts.models import SocialAccount

    return list(SocialAccount.objects.filter(company=company).order_by("username"))


@company_required("ai.use")
def brief(request):
    from .models import BusinessBrief

    company = request.company
    accounts = _accounts(company)
    conta = request.GET.get("conta") or request.POST.get("conta") or ""
    account = next((a for a in accounts if str(a.pk) == conta), None)
    general = brain.general_brief(company)
    if account:
        obj = BusinessBrief.objects.filter(company=company, social_account=account).first() or \
            BusinessBrief(company=company, social_account=account)
    else:
        obj = general
    if request.method == "POST" and account and request.POST.get("remover"):
        if obj.pk:
            obj.delete()
            log_action("team.brief_removed", request=request, data={"account": account.username})
        messages.success(request, f"@{account.username} volta a usar a ficha geral.")
        return redirect(f"{reverse('team:brief')}?conta={account.pk}")
    initial = None
    if account and not obj.pk and request.GET.get("copiar"):
        initial = {f: getattr(general, f) for f in BriefForm.Meta.fields}
    form = BriefForm(request.POST or None, instance=obj, initial=initial)
    if request.method == "POST" and form.is_valid():
        b = form.save(commit=False)
        b.company, b.social_account, b.updated_by = company, account, request.user
        b.save()
        log_action("team.brief_saved", request=request, obj=b)
        who = f"@{account.username}" if account else "todas as contas sem ficha própria"
        messages.success(request, f"Ficha salva. Os agentes vão usar essas respostas para {who}.")
        return redirect(request.POST.get("next") or f"{reverse('team:brief')}?conta={conta}")
    own = {b.social_account_id: b for b in BusinessBrief.objects.filter(company=company, social_account__isnull=False)}
    tabs = [{"key": "", "label": "Geral", "brief": general, "own": True}] + [
        {"key": str(a.pk), "label": f"@{a.username}", "brief": own.get(a.pk),
         "own": bool(own.get(a.pk) and own[a.pk].answered)} for a in accounts]
    return render(request, "team/brief.html", {"form": form, "brief": obj, "account": account, "tabs": tabs,
                                               "conta": conta, "general": general,
                                               "next": request.GET.get("next", "")})


@company_required("ai.use")
def campaign_new(request):
    company = request.company
    form = CampaignForm(request.POST or None, company=company)
    if request.method == "POST" and form.is_valid():
        c = form.save(commit=False)
        c.company, c.created_by = company, request.user
        c.save()
        log_action("team.campaign_created", request=request, obj=c)
        dispatch(spy_task, c.pk, request.user.pk)
        messages.info(request, "O Espião começou a estudar os concorrentes. Em instantes os 3 começos aparecem aqui.")
        return redirect("team:campaign", pk=c.pk)
    return render(request, "team/campaign_new.html", {"form": form, "brief": brain.general_brief(company)})


def _campaign(request, pk):
    return get_object_or_404(TeamCampaign.objects.select_related("company", "social_account"), pk=pk,
                             company=request.company)


def _steps(c):
    order = ["espiao", "roteiro", "producao", "aprovacao", "pronto"]
    cur = order.index(c.stage) + 1 if c.stage in order else 1
    labels = ["Diretor", "Espião", "Copywriter", "Produção", "Aprovação", "Pronto"]
    done_diretor = brain.brief_of(c.company, c.social_account).complete
    out = []
    for i, label in enumerate(labels):
        state = ("done" if done_diretor else "todo") if i == 0 else \
            ("done" if i < cur or c.stage == "pronto" else "current" if i == cur else "todo")
        out.append({"label": label, "state": state})
    return out


@company_required("ai.use")
def campaign(request, pk):
    c = _campaign(request, pk)
    pieces = list(c.pieces.prefetch_related("assets").select_related("publication", "source_asset"))
    videos = MediaAsset.objects.filter(company=request.company, kind=MediaAsset.KIND_VIDEO,
                                       deleted_at__isnull=True).order_by("-created_at")[:30]
    working = (c.stage == TeamCampaign.Stage.ESPIAO and not c.hooks and not c.last_error) or \
        (c.chosen_hook is not None and not c.texts and not c.last_error) or any(p.status == ST.GERANDO for p in pieces)
    ctx = {"c": c, "pieces": pieces, "videos": videos, "working": working,
           "can_approve": user_can(request, "publication.approve"),
           "texts_form": TextsForm(initial=TextsForm.initial_from(c.texts or {})) if c.texts else None,
           "steps": _steps(c),
           "page_url": request.build_absolute_uri(f"/c/{c.page_slug}/"),
           "leads": c.leads.all()[:5], "leads_count": c.leads.count(),
           "brief_own": bool(brain.account_brief(c.company, c.social_account))}
    ctx.update(_traffic(request, c, pieces))
    return render(request, "team/campaign.html", ctx)


def _traffic(request, c, pieces):
    """Agente Tráfego: peças publicadas que podem ser impulsionadas e os resultados dos impulsionamentos."""
    from urllib.parse import urlencode

    from django.db.models import Sum

    from apps.ads.models import AdCampaign
    from apps.ads.services import connection

    plan = brain.traffic_plan(c)
    pubs = [p.publication for p in pieces if p.publication and p.publication.external_id]
    params = urlencode({k: plan[k] for k in ("objective", "daily_budget", "days")})
    boostable = [{"pub": pub, "url": reverse("ads:boost", args=[pub.external_id]) + "?" + params} for pub in pubs]
    ads = (AdCampaign.objects.filter(company=c.company, publication__in=[p.pk for p in pubs])
           .annotate(spend=Sum("daily__spend"), results=Sum("daily__results"), reach=Sum("daily__reach"))
           .order_by("-created_at")) if pubs else []
    return {"traffic": {"plan": plan, "boostable": boostable, "ads": ads,
                        "connected": bool(connection(c.company)),
                        "can_manage": user_can(request, "ads.manage")}}


@company_required("ai.use")
@require_POST
def campaign_action(request, pk, op):
    c = _campaign(request, pk)
    try:
        if op == "espiao":
            c.hooks, c.chosen_hook, c.last_error, c.stage = [], None, "", TeamCampaign.Stage.ESPIAO
            c.save(update_fields=["hooks", "chosen_hook", "last_error", "stage", "updated_at"])
            dispatch(spy_task, c.pk, request.user.pk)
            messages.info(request, "O Espião voltou ao trabalho.")
        elif op == "ganchos":
            brain.write_hooks(c, request.user)
            messages.success(request, "Três novos começos prontos.")
        elif op == "escolher":
            idx = int(request.POST.get("hook", -1))
            custom = (request.POST.get("custom") or "").strip()
            if custom:
                c.hooks = (c.hooks + [custom[:120]])[-4:]
                idx = len(c.hooks) - 1
            if not 0 <= idx < len(c.hooks):
                raise brain.TeamError("Escolha um dos começos.")
            c.chosen_hook, c.texts, c.last_error = idx, {}, ""
            c.save(update_fields=["hooks", "chosen_hook", "texts", "last_error", "updated_at"])
            dispatch(package_task, c.pk, request.user.pk)
            messages.info(request, "Começo escolhido. O Copywriter está escrevendo tudo e o time vai produzir as peças.")
        elif op == "textos":
            form = TextsForm(request.POST)
            if form.is_valid():
                c.texts = form.apply(c.texts or {})
                c.save(update_fields=["texts", "updated_at"])
                messages.success(request, "Textos atualizados. Use \"Refazer\" nas peças para aplicar.")
        elif op == "editar-video":
            asset = get_object_or_404(MediaAsset, pk=request.POST.get("asset"), company=request.company,
                                      kind=MediaAsset.KIND_VIDEO)
            piece = CampaignPiece.objects.create(campaign=c, kind=K.EDITADO, source_asset=asset)
            opts = {k: request.POST.get(k) == "on" for k in ("cut_silence", "captions", "zoom", "music")}
            dispatch(piece_task, piece.pk, request.user.pk, opts)
            messages.info(request, "O Editor de vídeo está cortando, legendando e colocando som.")
        elif op == "producao":
            for piece in pipeline.create_pieces(c):
                if piece.kind in pipeline.MEDIA_KINDS:
                    dispatch(piece_task, piece.pk, request.user.pk)
            messages.info(request, "Peças em produção.")
        elif op == "pagina":
            c.page_published = not c.page_published
            c.save(update_fields=["page_published", "updated_at"])
            messages.success(request, "Página publicada." if c.page_published else "Página tirada do ar.")
        else:
            raise Http404
    except brain.TeamError as exc:
        messages.error(request, str(exc))
    return redirect("team:campaign", pk=c.pk)


@company_required("ai.use")
@require_POST
def piece_action(request, pk, op):
    piece = get_object_or_404(CampaignPiece.objects.select_related("campaign"), pk=pk,
                              campaign__company=request.company)
    try:
        if op == "aprovar":
            msg = pipeline.approve(piece, request.user, can_approve=user_can(request, "publication.approve"))
            log_action("team.piece_approved", request=request, obj=piece)
            messages.success(request, msg)
        elif op == "ajustar":
            pipeline.ask_adjustment(piece, request.POST.get("feedback", ""))
            messages.info(request, "Ajuste anotado. Edite os textos se precisar e clique em Refazer.")
        elif op == "refazer":
            if piece.kind in pipeline.MEDIA_KINDS:
                if piece.publication_id:
                    raise brain.TeamError("Esta peça já virou publicação. Ajuste por Publicações.")
                dispatch(piece_task, piece.pk, request.user.pk)
                messages.info(request, "Refazendo a peça.")
            else:
                piece.mark(ST.PRONTO, feedback="")
        elif op == "email-teste":
            email = (piece.campaign.texts or {}).get("email") or {}
            send_mail(email.get("assunto") or piece.campaign.title, email.get("texto") or "", None,
                      [request.user.email], fail_silently=False)
            messages.success(request, f"E-mail de teste enviado para {request.user.email}.")
        else:
            raise Http404
    except brain.TeamError as exc:
        messages.error(request, str(exc))
    except Exception as exc:  # noqa: BLE001 — e-mail
        if op != "email-teste":
            raise
        messages.error(request, f"Não foi possível enviar o e-mail: {exc}")
    return redirect("team:campaign", pk=piece.campaign_id)



@company_required("inbox.reply")
def comercial(request):
    from .models import BusinessBrief, CampaignLead, SalesDraft

    company = request.company
    convs = sales.pending_conversations(company)
    comments = sales.pending_comments(company)
    drafts = SalesDraft.objects.filter(company=company, status=SalesDraft.Status.PRONTA)
    by_conv = {d.conversation_id: d for d in drafts if d.conversation_id}
    by_comment = {d.comment_id: d for d in drafts if d.comment_id}
    for cv in convs:
        cv.draft = by_conv.get(cv.pk)
        cv.history = list(cv.messages.order_by("-sent_at")[:4])[::-1]
    for cm in comments:
        cm.draft = by_comment.get(cm.pk)
    tab = request.GET.get("aba") or ("direct" if convs else "comentarios" if comments else "contatos")
    leads = CampaignLead.objects.filter(company=company).select_related("campaign")[:100]
    brief = BusinessBrief.objects.filter(company=company, social_account__isnull=True).first()
    return render(request, "team/comercial.html", {
        "convs": convs, "comments": comments, "leads": leads, "tab": tab,
        "lead_statuses": CampaignLead.Status.choices, "auto_drafts": bool(brief and brief.auto_drafts),
        "private": sales.private_ok(company), "new_leads": sum(1 for x in leads if x.status == "novo")})


@company_required("inbox.reply")
@require_POST
def comercial_action(request, op, pk=0):
    from apps.inbox.models import Conversation

    from .models import BusinessBrief, CampaignLead, SalesDraft

    company = request.company
    back = request.POST.get("aba", "")
    try:
        if op == "preparar":
            dispatch(sales_prepare_task, company.pk, request.user.pk)
            messages.info(request, "O Comercial está preparando as respostas. Atualize a página em instantes.")
        elif op == "rascunho":
            sales.draft_conversation(get_object_or_404(Conversation, pk=pk, company=company), request.user)
        elif op == "enviar":
            draft = get_object_or_404(SalesDraft, pk=pk, company=company, status=SalesDraft.Status.PRONTA)
            sales.send(draft, request.user, request.POST.get("text"))
            messages.success(request, "Resposta enviada.")
        elif op == "descartar":
            SalesDraft.objects.filter(pk=pk, company=company).update(status=SalesDraft.Status.DESCARTADA)
        elif op == "automatico":
            brief = brain.general_brief(company)
            brief.auto_drafts = request.POST.get("on") == "1"
            brief.save(update_fields=["auto_drafts", "updated_at"])
        elif op == "contato":
            status = request.POST.get("status")
            if status in CampaignLead.Status.values:
                CampaignLead.objects.filter(pk=pk, company=company).update(status=status)
            back = "contatos"
        else:
            raise Http404
    except brain.TeamError as exc:
        messages.error(request, str(exc))
    BusinessBrief  # noqa: B018
    url = reverse("team:comercial")
    return redirect(f"{url}?aba={back}" if back else url)


@company_required("inbox.reply")
def leads_csv(request):
    import csv

    from django.http import HttpResponse

    from .models import CampaignLead

    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="contatos-campanhas.csv"'
    resp.write("\ufeff")
    w = csv.writer(resp, delimiter=";")
    w.writerow(["Data", "Nome", "WhatsApp", "E-mail", "Mensagem", "Campanha", "Situação"])
    for x in CampaignLead.objects.filter(company=request.company).select_related("campaign"):
        w.writerow([f"{timezone.localtime(x.created_at):%d/%m/%Y %H:%M}", x.name, x.phone, x.email, x.message,
                    x.campaign.title if x.campaign else "", x.get_status_display()])
    log_action("team.leads_export", request=request)
    return resp


@company_required("inbox.reply")
@require_POST
def suggest_reply(request, pk):
    from apps.inbox.models import InstagramComment

    c = get_object_or_404(InstagramComment, pk=pk, company=request.company)
    try:
        draft = sales.draft_comment(c, request.user)
    except brain.TeamError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse({"reply": draft.text, "draft": draft.pk})


@company_required("ai.use")
def ti(request):
    return render(request, "team/ti.html", {"checks": health.checks(request.company)})


def _client_ip(request):
    return (request.META.get("HTTP_X_FORWARDED_FOR") or request.META.get("REMOTE_ADDR") or "").split(",")[0].strip()


def public_page(request, slug):
    from apps.core.sales import digest, limited

    from .forms import LeadForm

    c = get_object_or_404(TeamCampaign.objects.select_related("company", "social_account"), page_slug=slug)
    member = request.user.is_authenticated and (getattr(request, "company", None) == c.company
                                                or request.user.is_master)
    if not c.page_published and not member:
        raise Http404
    page = (c.texts or {}).get("pagina") or {}
    company = c.company
    digits = re.sub(r"\D", "", company.whatsapp or "")
    if digits and not digits.startswith("55") and len(digits) <= 11:
        digits = "55" + digits
    cta_url = (f"https://wa.me/{digits}?text=" + quote(f"Oi! Vi a campanha {c.title} e quero saber mais.")
               if digits else company.website or (f"https://instagram.com/{c.social_account.username}"
                                                  if c.social_account else ""))
    form, sent = LeadForm(request.POST or None), request.GET.get("enviado") == "1"
    if request.method == "POST":
        if not c.page_published:
            form.add_error(None, "A página ainda é uma prévia: o formulário funciona depois de publicada.")
        elif limited("team-lead:" + digest(_client_ip(request)), 5, 3600):
            form.add_error(None, "Muitos envios seguidos. Tente de novo mais tarde ou chame no WhatsApp.")
        elif form.is_valid():
            if not form.cleaned_data.get("website"):  # campo-isca para robôs
                lead = form.save(commit=False)
                lead.company, lead.campaign, lead.consent = company, c, True
                lead.save()
                from apps.notifications.services import notify_company

                notify_company(company, f"Novo contato na página: {lead.name}",
                               f"{lead.phone} · campanha {c.title}", link=reverse("team:comercial") + "?aba=contatos",
                               level="success")
            return redirect(f"/c/{slug}/?enviado=1#contato")
    piece = c.pieces.filter(kind=K.CARROSSEL, status__in=[ST.PRONTO, ST.APROVADO]).first()
    from apps.media_library.services import signed_media_url

    images = [signed_media_url(a, "original") for a in piece.assets.all()[:6]] if piece else []
    return render(request, "team/public_page.html", {"c": c, "company": company, "page": page, "cta_url": cta_url,
                                                     "images": images, "preview": not c.page_published,
                                                     "form": form, "sent": sent})
