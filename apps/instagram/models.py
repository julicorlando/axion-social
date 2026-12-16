from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class OAuthState(models.Model):
    """State de OAuth de uso único, vinculado ao usuário e à empresa."""

    state = models.CharField(max_length=128, unique=True)
    provider = models.CharField(max_length=20)
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="+")
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class UsedOAuthCode(models.Model):
    """Hash de códigos de autorização já trocados (proteção contra reutilização)."""

    code_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)


class WebhookEvent(models.Model):
    STATUS = [("PENDENTE", "Pendente"), ("PROCESSADO", "Processado"), ("IGNORADO", "Ignorado"),
              ("ERRO", "Erro")]
    dedup_key = models.CharField(max_length=64, unique=True)
    object_type = models.CharField(max_length=30)
    field = models.CharField(max_length=60, blank=True)
    entry_id = models.CharField(max_length=64, db_index=True)
    company = models.ForeignKey("companies.Company", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="webhook_events")
    social_account = models.ForeignKey("social_accounts.SocialAccount", null=True, blank=True,
                                       on_delete=models.SET_NULL, related_name="webhook_events")
    payload = models.JSONField()
    status = models.CharField(max_length=12, choices=STATUS, default="PENDENTE", db_index=True)
    error = models.TextField(blank=True)
    received_at = models.DateTimeField(default=timezone.now)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at"]


class DataDeletionRequest(TimeStampedModel):
    confirmation_code = models.CharField(max_length=40, unique=True)
    external_user_id = models.CharField(max_length=64)
    source = models.CharField(max_length=30, default="meta_callback")
    status = models.CharField(max_length=20, default="CONCLUIDA")
    accounts_affected = models.PositiveIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)
