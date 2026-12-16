from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.core.utils import random_token, sha256


class ApiKey(TimeStampedModel):
    """Chave de API por empresa. Apenas o hash é armazenado."""

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="api_keys")
    name = models.CharField("nome", max_length=100)
    prefix = models.CharField(max_length=12, db_index=True)
    key_hash = models.CharField(max_length=64, unique=True)
    scopes = models.JSONField(default=list, blank=True)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    SCOPES = [("read", "Leitura"), ("write", "Escrita"), ("publish", "Publicar/agendar")]

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "chave de API"

    @classmethod
    def generate(cls, company, name, scopes, user):
        raw = "axs_" + random_token(30)
        obj = cls.objects.create(company=company, name=name, prefix=raw[:12], key_hash=sha256(raw),
                                 scopes=scopes, created_by=user)
        return obj, raw

    @property
    def is_active(self):
        return self.revoked_at is None and (self.expires_at is None or self.expires_at > timezone.now())
