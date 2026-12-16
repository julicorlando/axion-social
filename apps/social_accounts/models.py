from datetime import timedelta

from django.db import models
from django.utils import timezone

from apps.core.crypto import EncryptedTextField
from apps.core.models import TimeStampedModel


class SocialAccount(TimeStampedModel):
    NETWORK_INSTAGRAM = "INSTAGRAM"
    NETWORK_CHOICES = [(NETWORK_INSTAGRAM, "Instagram")]

    PROVIDER_INSTAGRAM_LOGIN = "INSTAGRAM_LOGIN"
    PROVIDER_FACEBOOK_LOGIN = "FACEBOOK_LOGIN"
    PROVIDER_CHOICES = [
        (PROVIDER_INSTAGRAM_LOGIN, "Instagram Login"),
        (PROVIDER_FACEBOOK_LOGIN, "Facebook Login"),
    ]

    STATUS_CONNECTED = "CONECTADA"
    STATUS_EXPIRED = "EXPIRADA"
    STATUS_DISCONNECTED = "DESCONECTADA"
    STATUS_ERROR = "ERRO"
    STATUS_CHOICES = [
        (STATUS_CONNECTED, "Conectada"),
        (STATUS_EXPIRED, "Token expirado"),
        (STATUS_DISCONNECTED, "Desconectada"),
        (STATUS_ERROR, "Com erro"),
    ]

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="social_accounts")
    network = models.CharField(max_length=20, choices=NETWORK_CHOICES, default=NETWORK_INSTAGRAM)
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default=PROVIDER_INSTAGRAM_LOGIN)
    external_id = models.CharField("ID da conta", max_length=64)
    app_scoped_id = models.CharField(max_length=64, blank=True)
    page_id = models.CharField("ID da página do Facebook", max_length=64, blank=True)
    username = models.CharField("usuário", max_length=100)
    name = models.CharField("nome", max_length=150, blank=True)
    account_type = models.CharField("tipo da conta", max_length=40, blank=True)
    profile_picture_url = models.URLField(max_length=1000, blank=True)
    followers_count = models.PositiveIntegerField(null=True, blank=True)
    follows_count = models.PositiveIntegerField(null=True, blank=True)
    media_count = models.PositiveIntegerField(null=True, blank=True)
    access_token = EncryptedTextField(blank=True, default="")
    token_obtained_at = models.DateTimeField(null=True, blank=True)
    token_expires_at = models.DateTimeField(null=True, blank=True)
    granted_scopes = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default=STATUS_CONNECTED)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    connected_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")

    class Meta:
        unique_together = [("company", "network", "external_id")]
        ordering = ["username"]
        verbose_name = "conta social"
        verbose_name_plural = "contas sociais"

    def __str__(self):
        return f"@{self.username}"

    @property
    def is_usable(self):
        return self.status == self.STATUS_CONNECTED and bool(self.access_token)

    @property
    def token_expiring_soon(self):
        return bool(self.token_expires_at) and self.token_expires_at < timezone.now() + timedelta(days=7)

    @property
    def graph_host(self):
        if self.provider == self.PROVIDER_FACEBOOK_LOGIN:
            return "https://graph.facebook.com"
        return "https://graph.instagram.com"

    def has_scope(self, *scopes):
        granted = set(self.granted_scopes or [])
        return any(s in granted for s in scopes)

    def mark_disconnected(self, reason=""):
        self.status = self.STATUS_DISCONNECTED
        self.access_token = ""
        self.last_error = reason
        self.save(update_fields=["status", "access_token", "last_error", "updated_at"])
