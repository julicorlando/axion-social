from celery import shared_task
from django.contrib.auth import get_user_model

from .models import CampaignPiece, TeamCampaign


def _user(user_id):
    return get_user_model().objects.filter(pk=user_id).first() if user_id else None


@shared_task(soft_time_limit=600)
def spy_task(campaign_id, user_id):
    """Espião + Estrategista + Copywriter (3 começos)."""
    from . import brain

    campaign = TeamCampaign.objects.filter(pk=campaign_id).first()
    if campaign is None:
        return
    user = _user(user_id)
    try:
        brain.find_champions(campaign)
        try:
            brain.study_champions(campaign, user)
        except brain.TeamError:
            pass
        brain.plan_strategy(campaign)
        brain.write_hooks(campaign, user)
    except brain.TeamError as exc:
        campaign.last_error = str(exc)[:500]
        campaign.save(update_fields=["last_error", "updated_at"])


@shared_task(soft_time_limit=600)
def package_task(campaign_id, user_id):
    """Copywriter escreve tudo e as peças são criadas e produzidas."""
    from . import brain, pipeline

    campaign = TeamCampaign.objects.filter(pk=campaign_id).first()
    if campaign is None:
        return
    user = _user(user_id)
    try:
        brain.write_package(campaign, user)
    except brain.TeamError as exc:
        campaign.last_error = str(exc)[:500]
        campaign.save(update_fields=["last_error", "updated_at"])
        return
    campaign.last_error = ""
    campaign.save(update_fields=["last_error", "updated_at"])
    for piece in pipeline.create_pieces(campaign):
        if piece.kind in pipeline.MEDIA_KINDS:
            dispatch(piece_task, piece.pk, user_id)


@shared_task(soft_time_limit=840, time_limit=900)
def piece_task(piece_id, user_id, options=None):
    from . import pipeline

    piece = CampaignPiece.objects.select_related("campaign__company").filter(pk=piece_id).first()
    if piece:
        pipeline.produce(piece, _user(user_id), **(options or {}))


@shared_task(soft_time_limit=300)
def sales_draft_task(conversation_id):
    """Mensagem nova no direct: o Comercial deixa a resposta pronta (se a empresa ativou)."""
    from apps.inbox.models import Conversation

    from . import brain, sales
    from .models import BusinessBrief

    conv = Conversation.objects.select_related("company").filter(pk=conversation_id).first()
    if conv is None:
        return
    brief = BusinessBrief.objects.filter(company=conv.company).first()
    if brief is None or not brief.auto_drafts:
        return
    try:
        sales.draft_conversation(conv)
    except brain.TeamError:
        pass


@shared_task(soft_time_limit=900)
def sales_prepare_task(company_id, user_id):
    from apps.companies.models import Company

    from . import sales

    company = Company.objects.filter(pk=company_id).first()
    if company:
        sales.prepare_all(company, _user(user_id))


def dispatch(task, *args):
    """Envia para a fila; se o Redis/Celery estiver fora, roda na hora."""
    try:
        task.delay(*args)
    except Exception:  # noqa: BLE001
        task(*args)
