"""Mensagens diretas e automações pela API oficial de mensagens do Instagram.

Conta via Login do Instagram: endpoints em ``graph.instagram.com/{ig-user-id}``.
Conta via Login Unificado: endpoints em ``graph.facebook.com/{ig-user-id}``,
usando o token de usuário de sistema da integração comercial.
Conta via Login do Facebook legado: endpoints na Página vinculada com o token da Página.
"""
import hashlib
import logging
from datetime import datetime
from datetime import timezone as dt_tz

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError
from apps.instagram.oauth import _debug_token

from .models import AutoReplyLog, AutoReplyRule, Conversation, DirectMessage

logger = logging.getLogger(__name__)
MSG_SCOPES = ("instagram_business_manage_messages", "instagram_manage_messages")


class MessagingError(Exception):
    pass


def can_message(account):
    return account.has_scope(*MSG_SCOPES)


def _dt(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / (1000 if value > 1e11 else 1), tz=dt_tz.utc)
    return parse_datetime((value or "").replace("+0000", "+00:00")) if value else None


def _is_unified_login(account):
    """Identifica o token do login unificado, inclusive em conexões já existentes.

    Não usa a validade do token como critério: a configuração pode criar tokens
    de sistema com ou sem expiração. O cache é vinculado à credencial atual.
    """
    if not settings.FACEBOOK_LOGIN_CONFIG_ID:
        return False
    fingerprint = hashlib.sha256(account.access_token.encode("utf-8")).hexdigest()
    key = f"axion:ig-token-kind:{account.pk}:{fingerprint}"
    token_type = cache.get(key)
    if token_type is None:
        info = _debug_token(account.access_token)
        token_type = info.get("type") or ""
        if not token_type:
            raise MessagingError("Não foi possível identificar o tipo de token Meta. Reconecte a conta.")
        cache.set(key, token_type, 3000)
    return token_type == "SYSTEM_USER"


def _page_context(account):
    """Retorna o cliente e o nó correto para mensagens, conforme o modo de login."""
    client = GraphClient.for_account(account)
    fingerprint = hashlib.sha256(account.access_token.encode("utf-8")).hexdigest()
    if account.provider != account.PROVIDER_FACEBOOK_LOGIN:
        return client, account.external_id
    if _is_unified_login(account):
        # Login unificado: token de usuário do sistema em graph.facebook.com/{ig-id}, sem Página.
        _ensure_subscription(account, client, account.external_id, fingerprint, IG_WEBHOOK_FIELDS)
        return client, account.external_id
    # Facebook Login legado, com token da Página.
    key = f"axion:pagetoken:{account.pk}:{fingerprint}"
    cached = cache.get(key)
    page_id = account.page_id
    if not page_id:
        pages = client.get("me/accounts", fields="id,access_token,instagram_business_account", limit=100)
        for p in pages.get("data", []):
            if (p.get("instagram_business_account") or {}).get("id") == account.external_id:
                page_id = p["id"]
                cached = p.get("access_token")
                account.page_id = page_id
                account.save(update_fields=["page_id"])
                break
    if not page_id:
        # Página concedida via portfólio: não aparece em me/accounts.
        from apps.instagram.oauth import pages_from_granular_scopes

        page_id = pages_from_granular_scopes(client, _debug_token(account.access_token)).get(account.external_id, "")
        if page_id:
            account.page_id = page_id
            account.save(update_fields=["page_id"])
    if not page_id:
        raise MessagingError("A conta não está vinculada a uma Página do Facebook.")
    if not cached:
        cached = client.get(page_id, fields="access_token").get("access_token")
        if not cached:
            raise MessagingError("Não foi possível obter o token da Página (verifique pages_show_list).")
    cache.set(key, cached, 3000)
    page_client = GraphClient(cached, "https://graph.facebook.com")
    _ensure_subscription(account, page_client, page_id, fingerprint, PAGE_WEBHOOK_FIELDS)
    return page_client, page_id


IG_WEBHOOK_FIELDS = "comments,messages"
PAGE_WEBHOOK_FIELDS = "messages"


def _ensure_subscription(account, client, node, fingerprint, fields):
    """Inscreve a conta (login unificado) ou a Página (legado) no app.

    Sem essa inscrição a Meta não entrega webhooks de Direct, mesmo com o campo
    ``messages`` assinado no painel do app.
    """
    key = f"axion:webhooksub:{account.pk}:{node}:{fingerprint}"
    if cache.get(key):
        return
    try:
        client.post(f"{node}/subscribed_apps", subscribed_fields=fields)
        cache.set(key, True, 86400)
    except (MetaAPIError, MetaTimeoutError) as exc:
        logger.warning("Não foi possível inscrever %s nos webhooks: %s", node, exc)


def sync_conversations(account, limit=25, max_pages=20):
    """Importa conversas acessíveis pela Meta, sem disparar automações de histórico."""
    if not can_message(account):
        raise MessagingError("Permissão de mensagens não concedida.")
    if not account.is_usable or not account.company.is_operational:
        raise MessagingError("Conta indisponível ou desconectada.")
    if account.token_expires_at and account.token_expires_at <= timezone.now():
        raise MessagingError("Token expirado. Reconecte a conta.")
    # Não importe o mesmo inbox privado para empresas distintas.
    if account.__class__.objects.filter(network=account.network, external_id=account.external_id,
                                         status=account.STATUS_CONNECTED).exclude(pk=account.pk).exists():
        raise MessagingError("Conta vinculada a mais de uma empresa. Resolva a conexão duplicada.")
    client, node = _page_context(account)
    params = {"platform": "instagram", "limit": limit,
              "fields": "id,updated_time,participants,messages.limit(20){id,message,from,created_time,attachments}"}
    own = {account.external_id, account.app_scoped_id, account.page_id, node} - {""}
    seen = set()
    cursors = set()
    n = 0
    for _ in range(max_pages):
        data = client.get(f"{node}/conversations", **params)
        for conv in data.get("data", []):
            thread_id = conv.get("id")
            if not thread_id or thread_id in seen:
                continue
            seen.add(thread_id)
            participants = (conv.get("participants") or {}).get("data", [])
            others = [p for p in participants if p.get("id") and p["id"] not in own]
            if len(others) != 1:
                continue
            other = others[0]
            with transaction.atomic():
                c, _ = Conversation.objects.get_or_create(
                    social_account=account, participant_id=other["id"],
                    defaults={"company": account.company, "participant_username": other.get("username", "")})
                c = Conversation.objects.select_for_update().get(pk=c.pk)
                c.thread_id = thread_id
                c.participant_username = other.get("username") or c.participant_username
                for m in reversed((conv.get("messages") or {}).get("data", [])):
                    _store_message(c, account, m, from_me=(m.get("from") or {}).get("id") in own)
                c.save()
            n += 1
        paging = data.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after")
        if not paging.get("next") or not after or after in cursors:
            break
        cursors.add(after)
        params["after"] = after
    return n


def _store_message(conv, account, m, automated=False, from_me=None):
    if not m.get("id"):
        return False
    if from_me is None:
        from_me = (m.get("from") or {}).get("id") == account.external_id
    sent = _dt(m.get("created_time")) or timezone.now()
    att = ""
    for a in (m.get("attachments") or {}).get("data", []):
        att = (a.get("image_data") or {}).get("url") or (a.get("video_data") or {}).get("url") or (a.get("file_url") or "") or att
    if not att.startswith(("https://", "http://")) or len(att) > 1000:
        att = ""
    _, created = DirectMessage.objects.get_or_create(
        conversation=conv, message_id=m["id"],
        defaults={"from_me": from_me, "text": m.get("message", "") or "", "attachment_url": att or "",
                  "sent_at": sent, "automated": automated})
    if created:
        if not conv.last_message_at or sent >= conv.last_message_at:
            conv.last_message_at = sent
            conv.snippet = (m.get("message") or "📎 anexo")[:200]
        if not from_me:
            conv.last_inbound_at = max(filter(None, [conv.last_inbound_at, sent]))
            conv.unread += 1
    return created


def send_text(account, recipient, text, *, comment_id=None):
    """Envia texto no direct. ``comment_id`` envia como resposta privada a um comentário."""
    client, node = _page_context(account)
    rec = {"comment_id": comment_id} if comment_id else {"id": recipient}
    import json

    return client.post(f"{node}/messages", recipient=json.dumps(rec), message=json.dumps({"text": text[:1000]}))


def reply_in_conversation(conv, text, user=None, automated=False):
    if not conv.window_open:
        raise MessagingError("A janela de 24 horas da Meta fechou: só é possível responder após uma nova "
                             "mensagem do contato.")
    resp = send_text(conv.social_account, conv.participant_id, text)
    DirectMessage.objects.create(conversation=conv, message_id=resp.get("message_id", ""), from_me=True,
                                 text=text, automated=automated)
    conv.last_message_at = timezone.now()
    conv.snippet = text[:200]
    conv.save(update_fields=["last_message_at", "snippet"])


# ------------------------------------------------------------------ automações

def handle_incoming_message(account, sender_id, text, mid, ts=None, username="", attachments=None, echo=False):
    """Registra Direct de entrada ou eco de saída, sem responder aos ecos."""
    if not mid or not sender_id:
        return None
    with transaction.atomic():
        conv, _ = Conversation.objects.get_or_create(
            social_account=account, participant_id=sender_id,
            defaults={"company": account.company, "participant_username": username})
        conv = Conversation.objects.select_for_update().get(pk=conv.pk)
        if username:
            conv.participant_username = username
        created = _store_message(conv, account, {"id": mid, "message": text,
                                                 "created_time": ts, "attachments": {"data": attachments or []}},
                                 from_me=echo)
        conv.save()
    if not created or echo:
        return None
    from apps.reposts import services as reposts

    mentions = [a for a in (attachments or []) if a.get("type") == "story_mention"]
    if mentions:
        # Marcação em story: vira um pedido de repost (o texto costuma vir vazio).
        reposts.register_mention(account, conv, sender_id, username, mid, mentions[0].get("file_url") or "")
        return None
    if reposts.handle_reply(account, conv, text):
        return None
    for rule in AutoReplyRule.objects.filter(company=account.company, active=True, trigger=AutoReplyRule.TRIGGER_DM):
        if rule.matches(text):
            return _fire(rule, source_id=mid, recipient=sender_id,
                         action=lambda r=rule: reply_in_conversation(conv, r.dm_text, automated=True))
    _team_draft(conv)
    return None


def _team_draft(conv):
    """Time de marketing: o Comercial prepara a resposta para revisão (nunca envia sozinho)."""
    try:
        from apps.team.models import BusinessBrief
        from apps.team.tasks import dispatch, sales_draft_task

        if BusinessBrief.objects.filter(company=conv.company).exists():  # a tarefa confere a ficha da conta
            transaction.on_commit(lambda: dispatch(sales_draft_task, conv.pk))
    except Exception:  # noqa: BLE001 — o atendimento não pode parar por causa do rascunho
        logger.exception("Falha ao pedir rascunho do Comercial")


def handle_comment(account, comment):
    """Comentário novo: aplica regras 'comentário → direct' (resposta privada + resposta pública opcional)."""
    if comment.is_own:
        return None
    from .moderation import moderate

    if moderate(account, comment):
        return None  # comentário escondido não dispara automações
    for rule in AutoReplyRule.objects.filter(company=account.company, active=True,
                                             trigger=AutoReplyRule.TRIGGER_COMMENT):
        if rule.media_id and rule.media_id != comment.media_id:
            continue
        if not rule.matches(comment.text):
            continue

        def act(r=rule):
            send_text(account, None, r.dm_text, comment_id=comment.comment_id)
            if r.public_reply:
                GraphClient.for_account(account).post(f"{comment.comment_id}/replies", message=r.public_reply)
                comment.replied = True
                comment.save(update_fields=["replied"])

        return _fire(rule, source_id=comment.comment_id, recipient=comment.username, action=act)
    return None


def _fire(rule, source_id, recipient, action):
    with transaction.atomic():
        log, created = AutoReplyLog.objects.get_or_create(rule=rule, source_id=source_id,
                                                          defaults={"recipient": recipient or ""})
        if not created:  # já respondido (webhook repetido ou sincronização)
            return log
    try:
        action()
        AutoReplyRule.objects.filter(pk=rule.pk).update(uses=rule.uses + 1)
    except (MetaAPIError, MetaTimeoutError, MessagingError) as exc:
        log.ok = False
        log.error = str(exc)[:500]
        log.save(update_fields=["ok", "error"])
        logger.warning("Automação %s falhou: %s", rule, exc)
    return log
