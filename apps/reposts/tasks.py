from celery import shared_task

from . import services
from .models import ClientRepost


@shared_task
def process_new_mention(repost_id):
    """Baixa a mídia marcada (o link da Meta expira) e pede autorização no direct."""
    repost = ClientRepost.objects.select_related("social_account", "company", "conversation").filter(pk=repost_id).first()
    if repost:
        services.process_new_mention(repost)
