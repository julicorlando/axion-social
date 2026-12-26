"""Orquestra a campanha: cria as peças, produz cada uma e cuida da aprovação e do agendamento."""
import logging

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.publications import services as pub_services
from apps.publications.models import PostType, Publication
from apps.publications.models import PublicationStatus as S

from . import media
from .brain import TeamError
from .models import CampaignPiece, TeamCampaign

logger = logging.getLogger(__name__)
K, ST = CampaignPiece.Kind, CampaignPiece.Status
MEDIA_KINDS = (K.MOTION, K.EDITADO, K.CARROSSEL, K.POST)
TEXT_KINDS = (K.PAGINA, K.ANUNCIO, K.EMAIL)


def create_pieces(campaign, kinds=None):
    """Cria as peças que ainda não existem. Peças de texto já nascem prontas para aprovar."""
    kinds = kinds or [K.MOTION, K.CARROSSEL, K.POST, K.PAGINA, K.ANUNCIO, K.EMAIL]
    existing = set(campaign.pieces.exclude(kind=K.EDITADO).values_list("kind", flat=True))
    created = []
    for kind in kinds:
        if kind in existing:
            continue
        status = ST.PRONTO if kind in TEXT_KINDS else ST.PENDENTE
        created.append(CampaignPiece.objects.create(campaign=campaign, kind=kind, status=status,
                                                    finished_at=timezone.now() if status == ST.PRONTO else None))
    _update_stage(campaign)
    return created


def produce(piece, user, **options):
    """Gera a mídia de uma peça (roda na fila do Celery)."""
    campaign = piece.campaign
    piece.mark(ST.GERANDO, error="")
    try:
        if piece.kind == K.MOTION:
            video, cover, info = media.render_motion(campaign, user, narrate=options.get("narrate", True))
            piece.assets.set([video, cover])
            piece.data = {**piece.data, **info, "video": video.pk, "cover": cover.pk}
        elif piece.kind == K.EDITADO:
            video, cover, info = media.auto_edit(campaign, piece.source_asset, user,
                                                 cut_silence=options.get("cut_silence", True),
                                                 captions=options.get("captions", True),
                                                 zoom=options.get("zoom", True),
                                                 with_music=options.get("music", True))
            piece.assets.set([video, cover])
            piece.data = {**piece.data, **info, "video": video.pk, "cover": cover.pk}
        elif piece.kind == K.CARROSSEL:
            assets = media.render_carousel(campaign, user)
            piece.assets.set(assets)
            piece.data = {**piece.data, "images": [a.pk for a in assets]}
        elif piece.kind == K.POST:
            asset = media.render_post(campaign, user)
            piece.assets.set([asset])
            piece.data = {**piece.data, "images": [asset.pk]}
        piece.mark(ST.PRONTO, data=piece.data)
    except (media.MediaError, TeamError) as exc:
        piece.mark(ST.ERRO, error=str(exc)[:500])
    except Exception as exc:  # noqa: BLE001 — erro inesperado não pode travar a peça em "gerando"
        logger.exception("Falha ao produzir peça %s", piece.pk)
        piece.mark(ST.ERRO, error=f"Erro inesperado: {exc}"[:500])
    _update_stage(campaign)
    return piece


def _update_stage(campaign):
    pieces = list(campaign.pieces.all())
    if not pieces:
        return
    if all(p.status == ST.APROVADO for p in pieces):
        stage = TeamCampaign.Stage.PRONTO
    elif any(p.status in (ST.PRONTO, ST.APROVADO, ST.AJUSTAR) for p in pieces):
        stage = TeamCampaign.Stage.APROVACAO
    else:
        stage = TeamCampaign.Stage.PRODUCAO
    if campaign.stage != stage and campaign.stage not in (TeamCampaign.Stage.ESPIAO, TeamCampaign.Stage.ROTEIRO):
        campaign.stage = stage
        campaign.save(update_fields=["stage", "updated_at"])


def _caption(campaign):
    t = campaign.texts or {}
    return (t.get("legenda") or campaign.hook or campaign.title)[:2000], (t.get("hashtags") or "")[:500]


def _next_slot(campaign):
    """Próximo horário recomendado pelo Estrategista que ainda não foi usado por outra peça da campanha."""
    used = set(Publication.objects.filter(team_pieces__campaign=campaign).exclude(scheduled_at=None)
               .values_list("scheduled_at", flat=True))
    now = timezone.now() + timezone.timedelta(minutes=15)
    for iso in (campaign.strategy or {}).get("slots", []):
        when = parse_datetime(iso)
        if when and when > now and when not in used:
            return when
    from apps.growth.besttime import next_slots

    for when in next_slots(campaign.company, 6, account=campaign.social_account, exclude=list(used)):
        if when > now and when not in used:
            return when
    return None


def approve(piece, user, can_approve=True):
    """Aprovação é sua: a peça vira publicação agendada no melhor horário (ou vai para a fila de aprovação)."""
    campaign = piece.campaign
    if piece.status not in (ST.PRONTO, ST.AJUSTAR):
        raise TeamError("Esta peça ainda não está pronta para aprovar.")
    msg = "Aprovado."
    if piece.kind in MEDIA_KINDS:
        from apps.social_accounts.models import SocialAccount

        account = campaign.social_account or SocialAccount.objects.filter(
            company=campaign.company, status=SocialAccount.STATUS_CONNECTED).first()
        if account is None:
            raise TeamError("Conecte uma conta do Instagram para publicar.")
        caption, hashtags = _caption(campaign)
        post_type = {K.MOTION: PostType.REELS, K.EDITADO: PostType.REELS, K.CARROSSEL: PostType.CAROUSEL,
                     K.POST: PostType.IMAGE}[piece.kind]
        ids = ([piece.data.get("video")] if post_type == PostType.REELS else list(piece.data.get("images", [])))
        with transaction.atomic():
            pub = piece.publication or Publication.objects.create(
                company=campaign.company, social_account=account, created_by=user, post_type=post_type,
                title=f"{campaign.title} · {piece.get_kind_display()}"[:150], caption=caption, hashtags=hashtags,
                timezone=campaign.company.timezone, is_ai_generated=True,
                internal_notes=f"Criada pelo Time de marketing (campanha #{campaign.pk}).")
            pub_services.set_media(pub, [i for i in ids if i])
            piece.publication = pub
            piece.save(update_fields=["publication", "updated_at"])
        when = _next_slot(campaign)
        pub.scheduled_at = when
        pub.save(update_fields=["scheduled_at", "updated_at"])
        try:
            if pub.status in (S.RASCUNHO, S.FALHOU, S.CANCELADO):
                pub_services.submit_for_approval(pub, user)
            if can_approve:
                pub_services.decide(pub, user, "APROVADO", "Aprovado no Time de marketing")
                pub.refresh_from_db()
                msg = (f"Aprovado e agendado para {timezone.localtime(pub.scheduled_at):%d/%m às %H:%M}."
                       if pub.status == S.AGENDADO else "Aprovado. Defina o horário em Publicações.")
            else:
                msg = "Enviado para a fila de aprovação."
        except pub_services.PublicationError as exc:
            raise TeamError(str(exc)) from exc
    elif piece.kind == K.PAGINA:
        campaign.page_published = True
        campaign.save(update_fields=["page_published", "updated_at"])
        msg = "Página publicada."
    piece.mark(ST.APROVADO, feedback="")
    _update_stage(campaign)
    return msg


def ask_adjustment(piece, feedback):
    piece.mark(ST.AJUSTAR, feedback=(feedback or "").strip()[:1000])
    _update_stage(piece.campaign)
