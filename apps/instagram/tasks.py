import logging
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from celery import shared_task
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.notifications.services import notify_company
from apps.social_accounts.models import SocialAccount

from .client import MetaAPIError, MetaTimeoutError
from .models import WebhookEvent
from .oauth import handle_api_error_on_account, refresh_instagram_token

logger = logging.getLogger(__name__)


@shared_task
def refresh_expiring_tokens():
    """Renova tokens de longa duração (Instagram Login) que expiram em até 15 dias."""
    now = timezone.now()
    qs = SocialAccount.objects.filter(
        provider=SocialAccount.PROVIDER_INSTAGRAM_LOGIN, status=SocialAccount.STATUS_CONNECTED,
        token_expires_at__lte=now + timedelta(days=15), token_obtained_at__lte=now - timedelta(hours=24),
    )
    done = 0
    for acc in qs:
        try:
            refresh_instagram_token(acc)
            done += 1
        except MetaAPIError as exc:
            handle_api_error_on_account(acc, exc)
            logger.warning("Falha ao renovar token de %s: %s", acc, exc)
        except MetaTimeoutError:
            logger.warning("Timeout ao renovar token de %s", acc)
    # contas cujo token já expirou
    for acc in SocialAccount.objects.filter(status=SocialAccount.STATUS_CONNECTED, token_expires_at__lt=now):
        acc.status = SocialAccount.STATUS_EXPIRED
        acc.save(update_fields=["status", "updated_at"])
        notify_company(acc.company, f"Token do Instagram @{acc.username} expirou", "Reconecte a conta.",
                       level="error", link=reverse("social_accounts:list"), email=True)
    return done


@shared_task
def process_pending_webhooks():
    from apps.inbox.models import InstagramComment

    count = 0
    for ev in WebhookEvent.objects.filter(status="PENDENTE").select_related("social_account")[:200]:
        try:
            change = ev.payload.get("change", {})
            value = change.get("value", {}) or {}
            if (not ev.social_account or not ev.social_account.is_usable or
                    not ev.social_account.company.is_operational or
                    ev.social_account.company_id != ev.company_id or
                    (ev.social_account.token_expires_at and ev.social_account.token_expires_at <= timezone.now())):
                ev.status = "IGNORADO"
                ev.payload = {"entry_id": ev.entry_id, "field": ev.field}
            elif ev.field == "comments":
                ts = value.get("timestamp") or ev.payload.get("time")
                commented_at = None
                if isinstance(ts, (int, float)):
                    commented_at = datetime.fromtimestamp(ts, tz=dt_timezone.utc)
                elif isinstance(ts, str):
                    commented_at = parse_datetime(ts)
                comment, created = InstagramComment.objects.update_or_create(
                    social_account=ev.social_account, comment_id=str(value.get("id", "")),
                    defaults={
                        "company": ev.social_account.company,
                        "media_id": str((value.get("media") or {}).get("id", "")),
                        "parent_id": str(value.get("parent_id", "") or ""),
                        "username": (value.get("from") or {}).get("username", ""),
                        "text": value.get("text", ""),
                        "commented_at": commented_at,
                        "is_own": (value.get("from") or {}).get("id") == ev.social_account.external_id,
                    },
                )
                if created:
                    from apps.inbox.messaging import handle_comment

                    handle_comment(ev.social_account, comment)
                ev.status = "PROCESSADO"
            elif ev.field == "mentions":
                # A central exibe somente os identificadores do evento recebido.
                ev.status = "PROCESSADO"
            elif ev.field in ("messaging", "messages"):
                from apps.inbox.messaging import handle_incoming_message

                msg = value.get("message") or {}
                sender = (value.get("sender") or {}).get("id")
                recipient = (value.get("recipient") or {}).get("id")
                own = {ev.social_account.external_id, ev.social_account.app_scoped_id,
                       ev.social_account.page_id} - {""}
                echo = bool(msg.get("is_echo")) or sender in own
                contact = recipient if echo else sender
                if msg.get("mid") and contact and contact not in own:
                    attachments = [{"file_url": (item.get("payload") or {}).get("url"), "type": item.get("type", "")}
                                   for item in msg.get("attachments", [])]
                    kwargs = {}
                    if attachments:
                        kwargs["attachments"] = attachments
                    if echo:
                        kwargs["echo"] = True
                    handle_incoming_message(ev.social_account, contact, msg.get("text", ""), msg["mid"],
                                            value.get("timestamp"), **kwargs)
                    ev.status = "PROCESSADO"
                else:
                    ev.status = "IGNORADO"
            else:
                ev.status = "IGNORADO"
        except Exception as exc:  # noqa: BLE001
            ev.status = "ERRO"
            ev.error = str(exc)[:1000]
        ev.processed_at = timezone.now()
        ev.save(update_fields=["status", "error", "processed_at", "payload"])
        count += 1
    return count


@shared_task
def sync_recent_directs():
    """Reconcilia a primeira página da caixa de entrada além dos webhooks."""
    from django.core.cache import cache

    from apps.inbox.messaging import MessagingError, can_message, sync_conversations

    done = 0
    for acc in SocialAccount.objects.filter(status=SocialAccount.STATUS_CONNECTED).select_related("company"):
        if not acc.is_usable or not acc.company.is_operational or not can_message(acc):
            continue
        key = f"axion:recent-directs:{acc.pk}"
        if not cache.add(key, True, 170):
            continue
        try:
            done += sync_conversations(acc, max_pages=1)
        except (MetaAPIError, MetaTimeoutError, MessagingError) as exc:
            logger.warning("Sincronização de Direct indisponível para conta %s: %s (código %s)",
                           acc.pk, type(exc).__name__, getattr(exc, "code", None))
    return done
