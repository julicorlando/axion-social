"""Exclusão completa de uma empresa e de todos os seus dados (LGPD art. 18, VI).

Fica só um comprovante mínimo (CompanyDeletionRecord) com os dados fiscais que a lei obriga a guardar por 5 anos.
"""
import logging

from django.db import transaction
from django.db.models import Count

from .models import CompanyDeletionRecord, Membership

logger = logging.getLogger(__name__)
FISCAL_YEARS = 5


def _revoke_meta_tokens(company):
    """Melhor esforço: revoga na Meta o acesso concedido pelas contas da empresa."""
    from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError

    tokens = [(a.access_token, a.graph_host) for a in company.social_accounts.all() if a.access_token]
    from apps.ads.models import AdsConnection

    conn = AdsConnection.objects.filter(company=company).first()
    if conn and conn.access_token:
        tokens.append((conn.access_token, "https://graph.facebook.com"))
    for token, host in tokens:
        if "facebook" not in host:
            continue  # o Login do Instagram não tem endpoint de revogação; o token é apagado abaixo
        try:
            GraphClient(token, host).delete("me/permissions")
        except (MetaAPIError, MetaTimeoutError):
            logger.info("Revogação na Meta falhou (token já inválido?)")


def _files(company):
    from apps.media_library.models import MediaAsset

    files = []
    if company.logo:
        files.append(company.logo)
    for asset in MediaAsset.objects.filter(company=company):
        files.extend(f for f in (asset.file, asset.publish_file, asset.thumbnail) if f)
    return files


def _exclusive_users(company):
    """Usuários que só pertencem a esta empresa, não são MASTER e não têm página no Axion Links."""
    ids = Membership.objects.filter(company=company).values_list("user_id", flat=True)
    from django.contrib.auth import get_user_model

    User = get_user_model()
    qs = (User.objects.filter(pk__in=ids, is_master=False).annotate(n=Count("memberships"))
          .filter(n=1))
    return [u for u in qs if not hasattr(u, "link_profile")]


def preview(company):
    from apps.media_library.models import MediaAsset
    from apps.publications.models import Publication

    return {"contas": company.social_accounts.count(), "publicacoes": Publication.objects.filter(company=company).count(),
            "midias": MediaAsset.objects.filter(company=company).count(),
            "usuarios_excluidos": len(_exclusive_users(company)),
            "membros": Membership.objects.filter(company=company).count()}


def purge_company(company, *, requested_by=None, reason=""):
    from apps.audit.services import log_action
    from apps.publications.models import PublicationMedia
    from apps.subscriptions.models import Invoice

    counts = preview(company)
    fiscal = [{"referencia": i.reference, "valor": str(i.amount), "vencimento": str(i.due_date),
               "pago_em": str(i.paid_at or ""), "status": i.status}
              for i in Invoice.objects.filter(subscription__company=company)]
    files = _files(company)
    users = _exclusive_users(company)
    avatars = [u.avatar for u in users if getattr(u, "avatar", None)]
    _revoke_meta_tokens(company)
    with transaction.atomic():
        record = CompanyDeletionRecord.objects.create(
            company_name=str(company)[:200], document=company.document or "",
            requested_by_email=getattr(requested_by, "email", "") or "",
            requested_by_master=bool(getattr(requested_by, "is_master", False)), reason=reason[:300],
            counts=counts, fiscal=fiscal)
        log_action("company.purged", user=requested_by, obj=record, data={**counts, "empresa": record.company_name})
        PublicationMedia.objects.filter(publication__company=company).delete()  # FK PROTECT nas mídias
        company.delete()
        for u in users:
            u.delete()
        for f in files + avatars:
            transaction.on_commit(lambda f=f: _delete_file(f), robust=True)
    return record


def _delete_file(field):
    try:
        field.storage.delete(field.name)
    except Exception:  # noqa: BLE001
        logger.warning("Não foi possível apagar o arquivo %s", field.name)


def purge_old_records():
    """Comprovantes fiscais vencem após 5 anos."""
    from datetime import timedelta

    from django.utils import timezone

    limit = timezone.now() - timedelta(days=365 * FISCAL_YEARS + 2)
    return CompanyDeletionRecord.objects.filter(deleted_at__lt=limit).delete()[0]
