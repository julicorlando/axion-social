"""Agente Comercial: prepara respostas para direct e comentários. Nada é enviado sem o ok de alguém da equipe.

Privacidade: o texto do cliente só vai para a IA quando todos os provedores ativos rodam no próprio servidor
(Ollama). Com provedores externos, o Comercial escreve uma resposta de acolhimento sem ler a mensagem.
"""

import logging

from django.db.models import Max, Q
from django.utils import timezone

from apps.artificial_intelligence import services as ai

from . import brain
from .models import SalesDraft

logger = logging.getLogger(__name__)


def private_ok(company):
    providers = ai.get_providers(company)
    return bool(providers) and all(p.provider == "ollama" for p in providers)


def _clean(text):
    return (text or "").strip().strip('"').strip()[:1000]


def pending_conversations(company, limit=30):
    """Conversas com janela aberta cuja última mensagem é do cliente."""
    from apps.inbox.models import Conversation

    since = timezone.now() - timezone.timedelta(hours=24)
    qs = (Conversation.objects.filter(company=company, last_inbound_at__gte=since)
          .annotate(last_out=Max("messages__sent_at", filter=Q(messages__from_me=True)))
          .select_related("social_account").order_by("-last_inbound_at"))
    return [c for c in qs[:limit * 2] if c.last_out is None or c.last_out < c.last_inbound_at][:limit]


def pending_comments(company, limit=30):
    from apps.inbox.models import InstagramComment

    return list(InstagramComment.objects.filter(company=company, is_own=False, replied=False, is_hidden=False)
                .select_related("social_account").order_by("-received_at")[:limit])


def draft_conversation(conv, user=None):
    company = conv.company
    if private_ok(company):
        history = list(conv.messages.order_by("-sent_at")[:8])[::-1]
        lines = "\n".join(f"{'Nós' if m.from_me else 'Cliente'}: {m.text[:400]}" for m in history if m.text)
        prompt = f"""Você é o Comercial do time de marketing e atende no direct do Instagram.
Conversa até agora:
{lines or 'Cliente: (enviou uma mídia)'}
Escreva a PRÓXIMA resposta nossa: curta (até 300 caracteres), simpática, no jeito da marca, que responda o que
foi perguntado com base na ficha do negócio e conduza para o próximo passo (agendar, comprar, WhatsApp).
Se não souber um preço ou prazo, diga que vai confirmar; nunca invente.
Responda SOMENTE com JSON: {{"resposta": "..."}}"""
    else:
        prompt = """Você é o Comercial do time de marketing. Um cliente mandou mensagem no direct.
Escreva uma resposta de acolhimento curta (até 220 caracteres), no jeito da marca, agradecendo o contato e
perguntando como pode ajudar ou convidando para o próximo passo descrito na ficha. Não cite preços.
Responda SOMENTE com JSON: {"resposta": "..."}"""
    text = _clean(brain.ask(company, user, "time_comercial", prompt, max_tokens=400, account=conv.social_account).get("resposta"))
    if not text:
        raise brain.TeamError("O Comercial não conseguiu escrever a resposta. Tente de novo.")
    SalesDraft.objects.filter(conversation=conv, status=SalesDraft.Status.PRONTA).delete()
    return SalesDraft.objects.create(company=company, conversation=conv, text=text)


def draft_comment(comment, user=None):
    company = comment.company
    if private_ok(company):
        text = brain.suggest_reply(company, user, comment.text, comment.username, account=comment.social_account)
    else:
        text = brain.suggest_reply(company, user, "", "", account=comment.social_account)
    text = _clean(text)
    if not text:
        raise brain.TeamError("O Comercial não conseguiu escrever a resposta. Tente de novo.")
    SalesDraft.objects.filter(comment=comment, status=SalesDraft.Status.PRONTA).delete()
    return SalesDraft.objects.create(company=company, comment=comment, text=text)


def prepare_all(company, user=None, limit=15):
    """Deixa resposta pronta para o que estiver esperando e ainda não tiver rascunho."""
    done = 0
    for conv in pending_conversations(company, limit):
        if not conv.sales_drafts.filter(status=SalesDraft.Status.PRONTA).exists():
            try:
                draft_conversation(conv, user)
                done += 1
            except brain.TeamError as exc:
                logger.info("Comercial (direct %s): %s", conv.pk, exc)
                break
    for cm in pending_comments(company, limit):
        if not cm.sales_drafts.filter(status=SalesDraft.Status.PRONTA).exists():
            try:
                draft_comment(cm, user)
                done += 1
            except brain.TeamError as exc:
                logger.info("Comercial (comentário %s): %s", cm.pk, exc)
                break
    return done


def send(draft, user, text):
    """Envia a resposta aprovada. Levanta brain.TeamError com mensagem amigável se falhar."""
    from apps.inbox.messaging import MessagingError, reply_in_conversation
    from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError

    text = (text or "").strip()
    if not text:
        raise brain.TeamError("Escreva a resposta.")
    try:
        if draft.conversation_id:
            reply_in_conversation(draft.conversation, text[:1000], user=user)
        else:
            c = draft.comment
            GraphClient.for_account(c.social_account).post(f"{c.comment_id}/replies", message=text[:2200])
            c.replied = True
            c.save(update_fields=["replied"])
    except MessagingError as exc:
        raise brain.TeamError(str(exc)) from exc
    except (MetaAPIError, MetaTimeoutError) as exc:
        raise brain.TeamError(f"A Meta não aceitou a resposta: {exc}") from exc
    draft.text, draft.status, draft.sent_by = text, SalesDraft.Status.ENVIADA, user
    draft.save(update_fields=["text", "status", "sent_by", "updated_at"])
    from apps.audit.services import log_action

    log_action("team.sales_reply", user=user, company=draft.company, obj=draft)
    return draft
