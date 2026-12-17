"""Operação humana do atendimento, sem cadastrar contatos nem enviar por IA."""
from datetime import timedelta
from statistics import mean

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.artificial_intelligence import services as ai
from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.companies.models import Membership
from apps.companies.roles import ADMIN, SOCIAL_MEDIA, user_can

from .models import Conversation, DirectMessage

INTENTS = {
    "welcome": "acolher e perguntar como a empresa pode ajudar",
    "information": "pedir esclarecimentos sobre a necessidade",
    "followup": "informar que a equipe verificará a solicitação",
    "closing": "agradecer e encerrar um atendimento",
}


def staff(company):
    return Membership.objects.filter(company=company, is_active=True, user__is_active=True,
                                     role__in=[ADMIN, SOCIAL_MEDIA]).select_related("user")


def response_stats(company, now):
    since = now - timedelta(days=30)
    pending, durations = {}, []
    events = DirectMessage.objects.filter(conversation__company=company, sent_at__gte=since,
                                           sent_at__lte=now).order_by("conversation_id", "sent_at", "pk")
    for m in events.iterator():
        if not m.from_me:
            pending.setdefault(m.conversation_id, m.sent_at)
        elif not m.automated and m.conversation_id in pending:
            durations.append((m.sent_at - pending.pop(m.conversation_id)).total_seconds() / 60)
    return round(mean(durations), 1) if durations else None, len(durations)


@company_required("inbox.view")
def board(request):
    conversations = Conversation.objects.filter(company=request.company).select_related("assigned_to", "social_account")
    label = request.GET.get("label", "").strip()[:80]
    if label:
        conversations = conversations.filter(label__icontains=label)
    assigned = request.GET.get("assigned", "")
    if assigned == "mine":
        conversations = conversations.filter(assigned_to=request.user)
    elif assigned == "none":
        conversations = conversations.filter(assigned_to__isnull=True)
    columns = [(key, title, conversations.filter(stage=key)[:100]) for key, title in Conversation.STAGES]
    avg, samples = response_stats(request.company, timezone.now())
    return render(request, "inbox/board.html", {
        "columns": columns, "staff": staff(request.company), "stages": Conversation.STAGES,
        "avg": avg, "samples": samples, "label": label, "assigned": assigned,
        "can_edit": user_can(request, "inbox.reply")})


@company_required("inbox.reply")
@require_POST
def update(request, pk):
    conv = get_object_or_404(Conversation, pk=pk, company=request.company)
    stage = request.POST.get("stage")
    if stage not in dict(Conversation.STAGES):
        messages.error(request, "Etapa inválida.")
        return redirect("inbox:board")
    assigned_id = request.POST.get("assigned", "")
    member = staff(request.company).filter(user_id=assigned_id).first() if assigned_id.isdigit() else None
    if assigned_id and not member:
        messages.error(request, "Selecione um membro ativo da empresa.")
        return redirect("inbox:board")
    Conversation.objects.filter(pk=conv.pk, company=request.company).update(
        stage=stage, assigned_to=member.user if member else None, label=request.POST.get("label", "")[:80].strip())
    log_action("inbox.workflow", request=request, obj=conv, data={"stage": stage})
    messages.success(request, "Atendimento atualizado.")
    return redirect("inbox:board")


@company_required("inbox.reply")
@require_POST
def suggest(request, pk):
    if not user_can(request, "ai.use"):
        raise PermissionDenied
    conv = get_object_or_404(Conversation, pk=pk, company=request.company)
    intent = INTENTS.get(request.POST.get("intent"))
    if not conv.window_open or not intent:
        messages.error(request, "Selecione uma intenção e uma conversa com janela aberta.")
    else:
        try:
            # Não envia texto, identificadores ou dados do cliente a provedores de IA.
            draft = ai.run(request.company, request.user, "sugestao_atendimento",
                           f"Escreva uma resposta genérica curta para {intent}. Não invente dados nem promessas.",
                           max_tokens=200)
            request.session[f"draft_reply_{request.company.pk}_{conv.pk}"] = draft[:1000]
        except ai.AIUnavailable:
            messages.error(request, "Não foi possível gerar a sugestão. Confira os créditos e a configuração de IA.")
    return redirect("inbox:conversation", pk=conv.pk)
