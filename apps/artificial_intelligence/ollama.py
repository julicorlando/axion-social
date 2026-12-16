"""Integração com o Ollama do próprio stack (serviço `ollama` no docker-compose)."""

import logging

import httpx
from django.conf import settings

from .models import AIProviderConfig

logger = logging.getLogger(__name__)


def ensure_global_provider():
    """Cria/atualiza o provedor global Ollama quando OLLAMA_BASE_URL está definido."""
    if not settings.OLLAMA_BASE_URL:
        return None
    cfg = AIProviderConfig.objects.filter(company__isnull=True, provider="ollama").first()
    if cfg is None:
        cfg = AIProviderConfig.objects.create(company=None, provider="ollama", base_url=settings.OLLAMA_BASE_URL,
                                              model=settings.OLLAMA_MODEL, is_active=True, is_default=True)
    elif cfg.base_url != settings.OLLAMA_BASE_URL or cfg.model != settings.OLLAMA_MODEL:
        cfg.base_url, cfg.model = settings.OLLAMA_BASE_URL, settings.OLLAMA_MODEL
        cfg.save(update_fields=["base_url", "model", "updated_at"])
    return cfg


def installed_models(base_url=None):
    base = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
    r = httpx.get(f"{base}/api/tags", timeout=10)
    r.raise_for_status()
    return [m.get("name", "") for m in r.json().get("models", [])]


def pull_model(model=None, base_url=None):
    """Baixa o modelo (idempotente). Pode levar alguns minutos na primeira vez."""
    model = model or settings.OLLAMA_MODEL
    base = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
    names = installed_models(base)
    wanted = model if ":" in model else f"{model}:latest"
    if wanted in names:
        return "ja_instalado"
    with httpx.Client(timeout=httpx.Timeout(10, read=3600)) as client:
        r = client.post(f"{base}/api/pull", json={"model": model, "stream": False})
        r.raise_for_status()
    logger.info("Modelo Ollama %s baixado.", model)
    return "baixado"
