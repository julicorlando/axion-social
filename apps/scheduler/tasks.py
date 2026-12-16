"""Agendamento e execução das publicações.

PostgreSQL é a fonte de verdade: o Celery Beat varre periodicamente as
publicações vencidas e as trava com SELECT ... FOR UPDATE SKIP LOCKED,
garantindo que apenas um worker processe cada publicação, mesmo após
reinicializações. Nada depende de tarefas futuras guardadas no Redis.
"""

import logging
import uuid
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.instagram.client import MetaAPIError, MetaTimeoutError
from apps.instagram.oauth import handle_api_error_on_account
from apps.instagram.publishing import PublishFatalError, PublishRetryableError, reconcile, run_publish_step
from apps.notifications.services import notify_company
from apps.publications.models import Publication
from apps.publications.models import PublicationStatus as S
from apps.publications.services import record, transition
from apps.publications.validation import validate_publication

logger = logging.getLogger(__name__)
BATCH = 20


def backoff_seconds(attempt: int) -> int:
    return min(60 * (2 ** max(attempt - 1, 0)), 3600)


@shared_task
def dispatch_due_publications():
    """Seleciona publicações vencidas e as envia para processamento."""
    now = timezone.now()
    claimed = []
    with transaction.atomic():
        qs = (Publication.objects.select_for_update(skip_locked=True)
              .filter(status=S.AGENDADO, scheduled_at__lte=now)
              .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now))
              .order_by("scheduled_at")[:BATCH])
        for pub in qs:
            token = uuid.uuid4().hex
            Publication.objects.filter(pk=pub.pk).update(status=S.PROCESSANDO, locked_at=now, lock_token=token)
            record(pub, "status", from_status=S.AGENDADO, to_status=S.PROCESSANDO, message="Iniciando publicação")
            claimed.append((pub.pk, token))
    for pk, token in claimed:
        transaction.on_commit(lambda pk=pk, token=token: process_publication.delay(pk, token))
    return len(claimed)


@shared_task(bind=True, max_retries=None, acks_late=True)
def process_publication(self, pub_id, lock_token):
    with transaction.atomic():
        pub = (Publication.objects.select_for_update(of=("self",)).select_related("social_account", "company")
               .filter(pk=pub_id).first())
        if pub is None or pub.status != S.PROCESSANDO or pub.lock_token != lock_token:
            return "ignorado"
        Publication.objects.filter(pk=pub.pk).update(locked_at=timezone.now())

    errors = validate_publication(pub, for_publish=True)
    if errors:
        return _fail(pub, " ".join(errors))
    if not pub.company.is_operational:
        return _fail(pub, "Empresa suspensa: publicação não realizada.")

    try:
        result = run_publish_step(pub)
    except MetaTimeoutError as exc:
        # Resultado desconhecido: nunca repetir às cegas.
        transition(pub, S.AGUARDANDO_RECONCILIACAO, message=str(exc), last_error=str(exc),
                   next_attempt_at=timezone.now() + timedelta(minutes=2))
        return "reconciliar"
    except PublishFatalError as exc:
        return _fail(pub, str(exc))
    except PublishRetryableError as exc:
        return _retry(pub, str(exc), exc.retry_in)
    except MetaAPIError as exc:
        if exc.is_auth_error:
            handle_api_error_on_account(pub.social_account, exc)
            return _fail(pub, f"Conta desconectada: {exc}")
        if exc.is_transient:
            return _retry(pub, str(exc), 900 if exc.is_rate_limit else None)
        return _fail(pub, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Erro inesperado ao publicar %s", pub.pk)
        return _retry(pub, f"Erro interno: {exc.__class__.__name__}")

    if result.state == "waiting":
        Publication.objects.filter(pk=pub.pk).update(locked_at=timezone.now())
        record(pub, "aguardando", message=result.message)
        self.apply_async(args=[pub.pk, lock_token], countdown=result.retry_in)
        return "aguardando"
    if result.state == "reconcile":
        transition(pub, S.AGUARDANDO_RECONCILIACAO, message=result.message, next_attempt_at=timezone.now())
        return "reconciliar"
    return _success(pub)


def _success(pub):
    pub.refresh_from_db()
    transition(pub, S.PUBLICADO, message="Publicado no Instagram", last_error="", lock_token="", locked_at=None)
    notify_company(pub.company, f"Publicado: {pub.title}", pub.permalink or "Publicação realizada com sucesso.",
                   level="success", link=reverse("publications:detail", args=[pub.uuid]))
    return "publicado"


def _retry(pub, message, retry_in=None):
    pub.refresh_from_db()
    attempts = pub.attempts + 1
    if attempts >= settings.PUBLISH_MAX_ATTEMPTS:
        return _fail(pub, f"{message} (limite de {attempts} tentativas atingido)", attempts=attempts)
    delay = retry_in or backoff_seconds(attempts)
    transition(pub, S.AGENDADO, message=f"Nova tentativa em {delay // 60 or 1} min: {message}", attempts=attempts,
               last_error=message, next_attempt_at=timezone.now() + timedelta(seconds=delay), lock_token="",
               locked_at=None)
    return "nova_tentativa"


def _fail(pub, message, attempts=None):
    pub.refresh_from_db()
    fields = {"last_error": message, "lock_token": "", "locked_at": None}
    if attempts is not None:
        fields["attempts"] = attempts
    transition(pub, S.FALHOU, message=message, **fields)
    notify_company(pub.company, f"Falha ao publicar: {pub.title}", message, level="error",
                   link=reverse("publications:detail", args=[pub.uuid]), email=True)
    return "falhou"


@shared_task
def recover_stuck_publications():
    """Publicações em PROCESSANDO há muito tempo (ex.: worker reiniciado)."""
    limit = timezone.now() - timedelta(minutes=settings.PUBLISH_PROCESSING_TIMEOUT_MINUTES)
    stuck = Publication.objects.filter(status=S.PROCESSANDO, locked_at__lt=limit)
    count = 0
    for pub in stuck:
        if pub.publish_requested_at or pub.container_id:
            transition(pub, S.AGUARDANDO_RECONCILIACAO, message="Processamento interrompido; verificando estado na Meta",
                       next_attempt_at=timezone.now(), lock_token="", locked_at=None)
        else:
            transition(pub, S.AGENDADO, message="Processamento interrompido antes do envio; reagendado",
                       next_attempt_at=timezone.now(), lock_token="", locked_at=None)
        count += 1
    return count


@shared_task
def reconcile_pending_publications():
    now = timezone.now()
    pubs = Publication.objects.filter(status=S.AGUARDANDO_RECONCILIACAO).filter(
        Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now)).select_related("social_account", "company")[:BATCH]
    results = {}
    for pub in pubs:
        results[pub.pk] = reconcile_one(pub)
    return results


def reconcile_one(pub):
    if not pub.social_account or not pub.social_account.is_usable:
        return "sem_conta"
    try:
        outcome = reconcile(pub)
    except (MetaAPIError, MetaTimeoutError) as exc:
        Publication.objects.filter(pk=pub.pk).update(next_attempt_at=timezone.now() + timedelta(minutes=10),
                                                     last_error=str(exc))
        return "erro"
    if outcome == "published":
        return _success(pub)
    if outcome == "retry":
        transition(pub, S.AGENDADO, message="Reconciliação: seguro tentar novamente", next_attempt_at=timezone.now())
        return "reagendado"
    # Desconhecido: aguarda mais um pouco; após 2h, falha para revisão manual.
    if pub.publish_requested_at and timezone.now() - pub.publish_requested_at > timedelta(hours=2):
        return _fail(pub, "Não foi possível confirmar a publicação na Meta. Verifique o perfil antes de tentar novamente.")
    Publication.objects.filter(pk=pub.pk).update(next_attempt_at=timezone.now() + timedelta(minutes=10))
    return "aguardando"
