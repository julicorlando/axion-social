import json
from datetime import datetime
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.campaigns.models import Campaign
from apps.companies.mixins import company_required
from apps.companies.roles import user_can
from apps.social_accounts.models import SocialAccount

from . import services
from .forms import PublicationForm
from .models import STATUS_COLORS, PostType, Publication, PublicationStatus
from .selectors import can_approve_publication, restrict_to_accounts, visible_publications
from .validation import caption_stats, validate_publication


@company_required("publication.view")
def publication_list(request):
    qs = visible_publications(request).select_related("social_account", "campaign", "responsible")
    if s := request.GET.get("status"):
        qs = qs.filter(status=s)
    if c := request.GET.get("campanha"):
        qs = qs.filter(campaign_id=c)
    if a := request.GET.get("conta"):
        qs = qs.filter(social_account_id=a)
    if t := request.GET.get("tipo"):
        qs = qs.filter(post_type=t)
    if q := request.GET.get("q", "").strip():
        qs = qs.filter(Q(title__icontains=q) | Q(caption__icontains=q))
    page = Paginator(qs.prefetch_related("media_items__asset"), 20).get_page(request.GET.get("page"))
    return render(request, "publications/list.html", {
        "page": page, "statuses": PublicationStatus.choices, "status_colors": STATUS_COLORS,
        "campaigns": Campaign.objects.filter(company=request.company),
        "accounts": SocialAccount.objects.filter(company=request.company),
    })


def _handle_form(request, pub=None):
    company = request.company
    if pub and not pub.is_editable:
        messages.warning(request, "Esta publicação não pode mais ser editada.")
        return redirect("publications:detail", uuid=pub.uuid)
    initial = {}
    if not pub and (d := request.GET.get("data")):
        try:
            initial["date"] = datetime.strptime(d[:10], "%Y-%m-%d").date()
            initial["time"] = "10:00"
        except ValueError:
            pass
    if not pub:
        initial["responsible"] = request.user
        first_acc = SocialAccount.objects.filter(company=company, status=SocialAccount.STATUS_CONNECTED).first()
        if first_acc:
            initial["social_account"] = first_acc
        if company.default_hashtags:
            initial["hashtags"] = company.default_hashtags
        if cid := request.GET.get("campanha"):
            initial["campaign"] = Campaign.objects.filter(company=company, pk=cid).first()
        if mid := request.GET.get("midia"):
            initial["media_ids"] = mid
        if (capa := request.GET.get("capa", "")).isdigit():
            initial["cover_id"] = capa
        if (tipo := request.GET.get("tipo")) in PostType.values:
            initial["post_type"] = tipo
    form = PublicationForm(request.POST or None, instance=pub, company=company, initial=initial)
    if request.method == "POST" and form.is_valid():
        action = request.POST.get("action", "draft")
        if action in ("schedule", "publish_now") and not user_can(request, "publication.schedule"):
            raise PermissionDenied("Você não tem permissão para agendar publicações.")
        with transaction.atomic():
            obj = form.save(commit=False)
            creating = obj.pk is None
            if creating:
                obj.company = company
                obj.created_by = request.user
            when = form.scheduled_datetime()
            if obj.status != PublicationStatus.AGENDADO:
                obj.scheduled_at = when
            cover_id = form.cleaned_data.get("cover_id") or ""
            if cover_id.isdigit():
                from apps.media_library.models import MediaAsset

                obj.cover_asset = MediaAsset.objects.filter(company=company, pk=int(cover_id)).first()
            obj.save()
            services.set_media(obj, form.cleaned_data["media_ids"])
            services.record(obj, "criada" if creating else "editada", request.user)
        try:
            if action == "approval":
                services.submit_for_approval(obj, request.user)
                messages.success(request, "Enviada para aprovação.")
            elif action == "schedule":
                services.schedule(obj, request.user, when)
                messages.success(request, "Publicação agendada.")
            elif action == "publish_now":
                services.publish_now(obj, request.user)
                messages.success(request, "Publicação enviada para a fila. Acompanhe o status.")
            else:
                if obj.status == PublicationStatus.AGENDADO and when and when != obj.scheduled_at:
                    services.reschedule(obj, request.user, when)
                messages.success(request, "Publicação salva.")
        except services.PublicationError as exc:
            messages.error(request, str(exc))
            return redirect("publications:edit", uuid=obj.uuid)
        log_action("publication.saved", request=request, obj=obj, data={"action": action})
        return redirect("publications:detail", uuid=obj.uuid)
    media = pub.ordered_media() if pub else []
    if not pub and initial.get("media_ids"):
        from apps.media_library.models import MediaAsset

        ids = [int(x) for x in str(initial["media_ids"]).split(",") if x.isdigit()]
        media = list(MediaAsset.objects.filter(company=company, pk__in=ids))
    from apps.growth.besttime import analyze, next_slots

    tz = ZoneInfo(company.timezone or "America/Recife")
    best_slots = [{"date": w.astimezone(tz).strftime("%Y-%m-%d"), "time": w.astimezone(tz).strftime("%H:%M"),
                   "label": w.astimezone(tz).strftime("%d/%m %Hh")} for w in next_slots(company, 4)]
    cover = pub.cover_asset if pub else None
    if not cover and str(initial.get("cover_id", "")).isdigit():
        from apps.media_library.models import MediaAsset

        cover = MediaAsset.objects.filter(company=company, pk=int(initial["cover_id"])).first()
    return render(request, "publications/form.html", {
        "form": form, "pub": pub, "media": media, "best_slots": best_slots, "cover": cover,
        "best_from_data": analyze(company)["enough"],
        "can_schedule": user_can(request, "publication.schedule"),
        "require_approval": company.require_approval,
    })


@company_required("publication.create")
def publication_create(request):
    return _handle_form(request)


@company_required("publication.create")
def publication_edit(request, uuid):
    return _handle_form(request, get_object_or_404(Publication, uuid=uuid, company=request.company))


@company_required("publication.view")
def publication_detail(request, uuid):
    pub = get_object_or_404(visible_publications(request), uuid=uuid)
    return render(request, "publications/detail.html", {"approval_link": request.session.pop("approval_link", ""),
        "pub": pub, "media": pub.ordered_media(), "events": pub.events.select_related("user")[:50],
        "approvals": pub.approval_comments.select_related("user"),
        "errors": validate_publication(pub, for_publish=True) if pub.is_editable else [],
        "stats": caption_stats(pub.full_caption),
        "can_edit": user_can(request, "publication.create") and pub.is_editable,
        "can_schedule": user_can(request, "publication.schedule"),
        "can_approve": user_can(request, "publication.approve") and can_approve_publication(request, pub),
    })


@company_required("publication.view")
@require_POST
def publication_action(request, uuid, op):
    pub = get_object_or_404(visible_publications(request), uuid=uuid)
    cap = {"aprovar": "publication.approve", "reprovar": "publication.approve", "alteracoes": "publication.approve",
           "cancelar": "publication.schedule", "duplicar": "publication.create", "enviar-aprovacao": "publication.create",
           "excluir": "publication.create", "tentar-novamente": "publication.schedule",
           "comentarios": "publication.schedule"}.get(op)
    if cap is None:
        raise Http404
    if not user_can(request, cap):
        raise PermissionDenied
    if cap == "publication.approve" and not can_approve_publication(request, pub):
        raise PermissionDenied
    comment = request.POST.get("comment", "").strip()
    try:
        if op == "aprovar":
            services.decide(pub, request.user, "APROVADO", comment)
            messages.success(request, "Publicação aprovada.")
        elif op == "reprovar":
            services.decide(pub, request.user, "REPROVADO", comment)
            messages.info(request, "Publicação reprovada e devolvida como rascunho.")
        elif op == "alteracoes":
            services.decide(pub, request.user, "ALTERACAO", comment)
            messages.info(request, "Alterações solicitadas.")
        elif op == "enviar-aprovacao":
            services.submit_for_approval(pub, request.user)
            messages.success(request, "Enviada para aprovação.")
        elif op == "cancelar":
            services.cancel(pub, request.user)
            messages.info(request, "Agendamento cancelado.")
        elif op == "tentar-novamente":
            when = max(pub.scheduled_at or timezone.now(), timezone.now())
            services.schedule(pub, request.user, when)
            messages.success(request, "Publicação reagendada para nova tentativa.")
        elif op == "comentarios":
            services.toggle_comments(pub, request.user)
            messages.success(request, "Comentários ativados." if pub.comments_enabled else "Comentários desativados.")
        elif op == "duplicar":
            new = services.duplicate(pub, request.user)
            messages.success(request, "Publicação duplicada.")
            return redirect("publications:edit", uuid=new.uuid)
        elif op == "excluir":
            if pub.status not in (PublicationStatus.RASCUNHO, PublicationStatus.CANCELADO):
                raise services.PublicationError("Apenas rascunhos e cancelados podem ser excluídos.")
            log_action("publication.deleted", request=request, obj=pub, data={"title": pub.title})
            pub.delete()
            messages.success(request, "Publicação excluída.")
            return redirect("publications:list")
    except services.PublicationError as exc:
        messages.error(request, str(exc))
    log_action(f"publication.{op}", request=request, obj=pub)
    return redirect("publications:detail", uuid=pub.uuid)


@company_required("publication.schedule")
@require_POST
def reschedule_json(request, uuid):
    """Usado pelo arrastar-e-soltar do calendário."""
    pub = get_object_or_404(Publication, uuid=uuid, company=request.company)
    try:
        body = json.loads(request.body or "{}")
        when = parse_datetime(body.get("start", ""))
        if when is None:
            raise services.PublicationError("Data inválida.")
        from zoneinfo import ZoneInfo

        if body.get("local") or timezone.is_naive(when):
            # horário de parede no fuso da publicação
            when = when.replace(tzinfo=None).replace(tzinfo=ZoneInfo(pub.timezone))
        services.reschedule(pub, request.user, when)
    except (services.PublicationError, ValueError) as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    log_action("publication.rescheduled", request=request, obj=pub)
    return JsonResponse({"ok": True})


@company_required("publication.approve")
def approvals(request):
    pubs = restrict_to_accounts(request, Publication.objects.filter(
        company=request.company, status=PublicationStatus.AGUARDANDO_APROVACAO)).order_by("scheduled_at", "created_at")
    return render(request, "publications/approvals.html", {"pubs": pubs.prefetch_related("media_items__asset")})


@company_required("publication.approve")
@require_POST
def approvals_bulk(request):
    ids = [i for i in request.POST.getlist("ids") if i]
    decision = request.POST.get("decision")
    if decision not in ("APROVADO", "REPROVADO"):
        raise Http404
    pubs = restrict_to_accounts(request, Publication.objects.filter(
        company=request.company, status=PublicationStatus.AGUARDANDO_APROVACAO, uuid__in=ids))
    done, failed = 0, 0
    for pub in pubs:
        try:
            services.decide(pub, request.user, decision, request.POST.get("comment", "").strip())
            done += 1
        except services.PublicationError:
            failed += 1
    log_action("publication.bulk_decision", request=request, data={"decision": decision, "count": done})
    verb = "aprovada(s)" if decision == "APROVADO" else "reprovada(s)"
    messages.success(request, f"{done} publicação(ões) {verb}." + (f" {failed} não puderam ser alteradas." if failed else ""))
    return redirect("publications:approvals")
