import logging

from celery import shared_task
from django.utils import timezone

from . import mercadopago as mp
from .models import LinkProfile, LinksSettings, LinkSubscription

logger = logging.getLogger(__name__)


@shared_task
def links_daily_maintenance():
    """Sincroniza assinaturas com o Mercado Pago e devolve ao Grátis quem passou do período pago."""
    if LinksSettings.get().mercadopago_ready:
        for sub in LinkSubscription.objects.filter(status__in=["pending", "authorized", "paused"]):
            try:
                mp.sync_preapproval(sub.preapproval_id)
            except mp.MercadoPagoError:
                logger.warning("Falha ao sincronizar assinatura %s", sub.preapproval_id, exc_info=True)
    expired = LinkProfile.objects.filter(plan=LinkProfile.PLAN_PREMIUM, premium_until__lt=timezone.now())
    return expired.update(plan=LinkProfile.PLAN_FREE, premium_manual=False)
