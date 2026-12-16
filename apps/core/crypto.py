"""Criptografia simétrica (Fernet) para tokens e segredos armazenados."""

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models


@lru_cache(maxsize=1)
def _fernet() -> MultiFernet:
    keys = [k.strip() for k in settings.FIELD_ENCRYPTION_KEYS if k.strip()]
    if not keys:
        if not settings.DEBUG and not getattr(settings, "TESTING_MODE", False):
            import os

            if os.environ.get("TESTING", "").lower() not in ("1", "true"):
                raise ImproperlyConfigured("Defina FIELD_ENCRYPTION_KEYS para criptografar tokens.")
        derived = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
        keys = [derived.decode()]
    return MultiFernet([Fernet(_as_fernet_key(k)) for k in keys])


def _as_fernet_key(raw: str) -> bytes:
    """Aceita uma chave Fernet válida ou deriva uma (SHA-256) de qualquer segredo forte.

    Permite usar segredos gerados automaticamente pelo Coolify (SERVICE_BASE64_*).
    """
    try:
        Fernet(raw.encode())
        return raw.encode()
    except (ValueError, TypeError):
        if len(raw) < 32:
            raise ImproperlyConfigured("FIELD_ENCRYPTION_KEYS: use uma chave com pelo menos 32 caracteres.")
        return base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest())


def encrypt(value: str) -> str:
    if value in (None, ""):
        return ""
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:  # chave trocada sem rotação
        raise ValueError("Não foi possível descriptografar o valor armazenado.") from exc


class EncryptedTextField(models.TextField):
    """Campo que grava o valor criptografado e devolve em texto puro."""

    def from_db_value(self, value, expression, connection):
        if value in (None, ""):
            return value
        return decrypt(value)

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value in (None, ""):
            return value
        return encrypt(value)
