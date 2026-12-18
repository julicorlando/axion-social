"""Exclusão automática de mídias já usadas.

Uma mídia é apagada quando TODAS as publicações que a usam já foram publicadas há mais de
``MEDIA_AUTO_DELETE_DAYS`` dias (padrão: 10). O post continua no Instagram e o histórico da
publicação continua no Axion (com link permanente); só o arquivo sai da biblioteca.

Nunca são apagadas:
- mídias que nunca foram usadas em publicação;
- mídias usadas em alguma publicação ainda não publicada (rascunho, agendada, em aprovação, com falha…);
- mídias marcadas como favoritas (é o jeito de "guardar" uma mídia);
- logotipos, templates e manuais de identidade;
- mídias usadas no editor de artes (templates e projetos salvos).
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_action
from apps.publications.models import PublicationMedia, PublicationStatus

from .models import MediaAsset

logger = logging.getLogger(__name__)

PROTECTED_CATEGORIES = ("logotipo", "template", "manual")


def retention_days():
    return int(getattr(settings, "MEDIA_AUTO_DELETE_DAYS", 10) or 0)


def _used_in_designer(asset, designer_texts):
    key = str(asset.uuid)
    return any(key in text for text in designer_texts)


def _designer_texts(company_id):
    from apps.designer.models import DesignProject

    return [str(c) for c in DesignProject.objects.filter(company_id=company_id).values_list("canvas_json", flat=True)]


def expired_assets(now=None, days=None):
    """Mídias cuja última publicação foi há mais de ``days`` dias e que não estão em uso em outro lugar."""
    days = retention_days() if days is None else days
    if days <= 0:
        return []
    now = now or timezone.now()
    cutoff = now - timedelta(days=days)
    used = (MediaAsset.objects.filter(usages__isnull=False, is_favorite=False)
            .exclude(category__in=PROTECTED_CATEGORIES).distinct())
    # Ainda em uso: alguma publicação não publicada ou publicada há menos de ``days`` dias.
    still_used = PublicationMedia.objects.exclude(
        publication__status=PublicationStatus.PUBLICADO, publication__published_at__lte=cutoff,
    ).values("asset_id")
    candidates = used.exclude(pk__in=still_used).select_related("company").order_by("company_id", "pk")
    texts_cache, out = {}, []
    for asset in candidates:
        if asset.company_id not in texts_cache:
            texts_cache[asset.company_id] = _designer_texts(asset.company_id)
        if not _used_in_designer(asset, texts_cache[asset.company_id]):
            out.append(asset)
    return out


def delete_asset(asset, reason="auto"):
    """Remove o vínculo com as publicações já publicadas, o registro e os arquivos da mídia."""
    from apps.publications import services as pub_services

    files = [asset.file, asset.publish_file, asset.thumbnail]
    with transaction.atomic():
        links = list(PublicationMedia.objects.filter(asset=asset).select_related("publication"))
        for link in links:
            pub_services.record(link.publication, "midia_apagada", None,
                                message=f"Mídia “{asset}” apagada automaticamente {retention_days()} dias após a publicação.")
        PublicationMedia.objects.filter(pk__in=[x.pk for x in links]).delete()
        name, company = str(asset), asset.company
        asset.delete()
    for f in files:
        if f:
            try:
                f.delete(save=False)
            except Exception:  # arquivo já ausente no storage não deve travar a limpeza
                logger.warning("Não foi possível apagar o arquivo %s", f.name, exc_info=True)
    log_action("media.auto_deleted", company=company, description=name, data={"reason": reason})


def purge_expired_media(now=None, days=None):
    count = 0
    for asset in expired_assets(now=now, days=days):
        try:
            delete_asset(asset)
            count += 1
        except Exception:
            logger.exception("Falha ao apagar a mídia %s", asset.pk)
    return count
