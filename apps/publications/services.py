"""Regras de negócio e transições de status das publicações."""

from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_action

from .models import (
    RESCHEDULABLE_STATUSES,
    ApprovalComment,
    PostType,
    Publication,
    PublicationEvent,
    PublicationMedia,
    PublicationStatus,
)
from .models import PublicationStatus as S
from .validation import validate_publication


class PublicationError(Exception):
    pass


def record(pub, event, user=None, *, from_status="", to_status="", message="", data=None):
    PublicationEvent.objects.create(publication=pub, user=user, event=event, from_status=from_status,
                                    to_status=to_status, message=message[:2000], data=data or {})


def transition(pub, to_status, user=None, message="", **fields):
    old = pub.status
    pub.status = to_status
    for k, v in fields.items():
        setattr(pub, k, v)
    pub.save()
    record(pub, "status", user, from_status=old, to_status=to_status, message=message)
    return pub


def set_media(pub, asset_ids):
    from apps.media_library.models import MediaAsset

    assets = {a.pk: a for a in MediaAsset.objects.filter(company=pub.company, pk__in=asset_ids, deleted_at__isnull=True)}
    with transaction.atomic():
        pub.media_items.all().delete()
        for pos, aid in enumerate(asset_ids):
            if aid in assets:
                PublicationMedia.objects.create(publication=pub, asset=assets[aid], position=pos)


def submit_for_approval(pub, user):
    if pub.status not in (S.RASCUNHO, S.FALHOU, S.CANCELADO, S.APROVADO):
        raise PublicationError("Esta publicação não pode ser enviada para aprovação agora.")
    errors = validate_publication(pub)
    if errors:
        raise PublicationError(" ".join(errors))
    return transition(pub, S.AGUARDANDO_APROVACAO, user, "Enviada para aprovação")


def decide(pub, user, decision, comment=""):
    if pub.status != S.AGUARDANDO_APROVACAO:
        raise PublicationError("A publicação não está aguardando aprovação.")
    ApprovalComment.objects.create(publication=pub, user=user, decision=decision, comment=comment)
    if decision == "APROVADO":
        # Se já tinha data definida, segue direto para o agendamento
        if pub.scheduled_at and pub.scheduled_at > timezone.now() and pub.social_account_id:
            if not validate_publication(pub, for_publish=True):
                return transition(pub, S.AGENDADO, user, "Aprovada e agendada", attempts=0, next_attempt_at=None)
        return transition(pub, S.APROVADO, user, "Aprovada")
    msg = "Reprovada" if decision == "REPROVADO" else "Alterações solicitadas"
    return transition(pub, S.RASCUNHO, user, f"{msg}: {comment}".strip(": "))


def schedule(pub, user, when):
    if pub.status not in RESCHEDULABLE_STATUSES:
        raise PublicationError("Publicações já realizadas ou em processamento não podem ser agendadas.")
    if pub.company.require_approval and pub.status not in (S.APROVADO, S.AGENDADO):
        raise PublicationError("Esta empresa exige aprovação antes do agendamento.")
    if when is None:
        raise PublicationError("Informe data e hora.")
    if when < timezone.now() - timezone.timedelta(minutes=1):
        raise PublicationError("A data de agendamento está no passado.")
    errors = validate_publication(pub, for_publish=True)
    if errors:
        raise PublicationError(" ".join(errors))
    _check_monthly_limit(pub, when)
    pub.scheduled_at = when
    transition(pub, S.AGENDADO, user, f"Agendada para {when.isoformat()}", attempts=0, next_attempt_at=None,
               last_error="", container_id="", child_container_ids=[], container_created_at=None,
               publish_requested_at=None)
    log_action("publication.scheduled", user=user, company=pub.company, obj=pub)
    return pub


def _check_monthly_limit(pub, when):
    plan = pub.company.plan
    if not plan:
        return
    start = when.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timezone.timedelta(days=32)).replace(day=1)
    count = (Publication.objects.filter(company=pub.company, status__in=[S.AGENDADO, S.PUBLICADO, S.PROCESSANDO],
                                        scheduled_at__gte=start, scheduled_at__lt=end)
             .exclude(pk=pub.pk).count())
    if count >= plan.max_scheduled_posts:
        raise PublicationError(f"Limite de {plan.max_scheduled_posts} publicações/mês do plano atingido.")


def publish_now(pub, user):
    schedule(pub, user, timezone.now())
    from apps.scheduler.tasks import dispatch_due_publications

    transaction.on_commit(lambda: dispatch_due_publications.delay())
    return pub


def reschedule(pub, user, when):
    if pub.status in (S.PUBLICADO, S.PROCESSANDO, S.AGUARDANDO_RECONCILIACAO):
        raise PublicationError("Não é possível alterar a data de uma publicação já realizada ou em andamento.")
    if pub.status == S.AGENDADO:
        return schedule(pub, user, when)
    old = pub.scheduled_at
    pub.scheduled_at = when
    pub.save(update_fields=["scheduled_at", "updated_at"])
    record(pub, "data_alterada", user, message=f"{old} → {when}")
    return pub


def cancel(pub, user):
    if pub.status not in (S.AGENDADO, S.APROVADO, S.AGUARDANDO_APROVACAO, S.FALHOU):
        raise PublicationError("Somente publicações agendadas, aprovadas ou pendentes podem ser canceladas.")
    return transition(pub, S.CANCELADO, user, "Agendamento cancelado")


def duplicate(pub, user):
    new = Publication.objects.create(
        company=pub.company, social_account=pub.social_account, campaign=pub.campaign,
        title=f"{pub.title} (cópia)"[:150], caption=pub.caption, hashtags=pub.hashtags,
        first_comment=pub.first_comment, alt_text=pub.alt_text, post_type=pub.post_type, timezone=pub.timezone,
        responsible=pub.responsible, internal_notes=pub.internal_notes, created_by=user,
        is_ai_generated=pub.is_ai_generated, collaborators=pub.collaborators, user_tags=pub.user_tags,
        trial_strategy=pub.trial_strategy, thumb_offset_ms=pub.thumb_offset_ms, audio_name=pub.audio_name,
        comments_enabled=pub.comments_enabled,
    )
    for item in pub.media_items.all():
        PublicationMedia.objects.create(publication=new, asset=item.asset, position=item.position)
    record(new, "duplicada", user, message=f"Cópia de #{pub.pk}")
    return new


def toggle_comments(pub, user):
    """Ativa/desativa os comentários de uma publicação já publicada (comment_enabled)."""
    from apps.instagram.client import GraphClient, MetaAPIError

    if pub.status != PublicationStatus.PUBLICADO or not pub.external_id or pub.post_type == PostType.STORY:
        raise PublicationError("Só é possível mudar os comentários de posts já publicados no feed ou Reels.")
    new = not pub.comments_enabled
    try:
        GraphClient.for_account(pub.social_account).post(pub.external_id, comment_enabled="true" if new else "false")
    except MetaAPIError as exc:
        raise PublicationError(f"A Meta recusou: {exc}") from exc
    pub.comments_enabled = new
    pub.save(update_fields=["comments_enabled", "updated_at"])
    record(pub, "comentarios_" + ("ativados" if new else "desativados"), user)
    return pub
