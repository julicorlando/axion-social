import logging

import httpx
from celery import shared_task
from django.conf import settings

from .ollama import ensure_global_provider, pull_model

logger = logging.getLogger(__name__)


@shared_task(time_limit=3700, soft_time_limit=3600)
def ensure_ollama_model():
    """Garante o provedor global e o modelo baixado no Ollama local."""
    if not settings.OLLAMA_BASE_URL:
        return "desativado"
    ensure_global_provider()
    try:
        return pull_model()
    except httpx.HTTPError as exc:
        logger.warning("Ollama indisponível: %s", exc)
        return "indisponivel"
