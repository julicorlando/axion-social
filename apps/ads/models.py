"""Tráfego pago (Meta Marketing API): contas de anúncio, campanhas e métricas diárias."""
from decimal import Decimal

from django.db import models
from django.utils import timezone

from apps.core.crypto import EncryptedTextField
from apps.core.models import TimeStampedModel

ADS_SCOPES = ("ads_read", "ads_management")


class AdsConnection(TimeStampedModel):
    """Token do Facebook Login com ads_read/ads_management de quem conectou (um por empresa)."""

    company = models.OneToOneField("companies.Company", on_delete=models.CASCADE, related_name="ads_connection")
    access_token = EncryptedTextField(blank=True, default="")
    fb_user_id = models.CharField(max_length=64, blank=True)
    fb_user_name = models.CharField(max_length=150, blank=True)
    granted_scopes = models.JSONField(default=list, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    connected_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    last_error = models.CharField(max_length=500, blank=True)

    class Meta:
        verbose_name = "conexão de anúncios"

    @property
    def can_read(self):
        return bool(self.access_token) and "ads_read" in (self.granted_scopes or []) or self.can_manage

    @property
    def can_manage(self):
        return bool(self.access_token) and "ads_management" in (self.granted_scopes or [])

    @property
    def is_expired(self):
        return bool(self.expires_at and self.expires_at < timezone.now())


class AdAccount(TimeStampedModel):
    STATUS_LABELS = {1: "Ativa", 2: "Desativada", 3: "Pagamento pendente", 7: "Em análise de risco",
                     8: "Liquidação pendente", 9: "Em período de carência", 100: "Encerramento pendente",
                     101: "Encerrada"}

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="ad_accounts")
    act_id = models.CharField("ID da conta", max_length=40)  # "act_123"
    name = models.CharField(max_length=200, blank=True)
    currency = models.CharField(max_length=8, default="BRL")
    timezone_name = models.CharField(max_length=60, blank=True)
    account_status = models.PositiveSmallIntegerField(default=1)
    amount_spent = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    is_active = models.BooleanField("usar no Axion", default=False)
    social_account = models.ForeignKey("social_accounts.SocialAccount", null=True, blank=True,
                                       on_delete=models.SET_NULL, related_name="ad_accounts",
                                       verbose_name="Instagram que aparece nos anúncios")
    page_id = models.CharField("ID da Página do Facebook (opcional)", max_length=40, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "act_id"], name="conta_anuncio_unica")]
        ordering = ["-is_active", "name"]

    def __str__(self):
        return self.name or self.act_id

    @property
    def status_label(self):
        return self.STATUS_LABELS.get(self.account_status, str(self.account_status))


class AdCampaign(TimeStampedModel):
    OBJECTIVES = {
        "OUTCOME_AWARENESS": "Reconhecimento (alcance)", "OUTCOME_ENGAGEMENT": "Engajamento",
        "OUTCOME_TRAFFIC": "Tráfego", "OUTCOME_LEADS": "Cadastros", "OUTCOME_SALES": "Vendas",
        "OUTCOME_APP_PROMOTION": "Promoção de app",
    }

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="ad_campaigns")
    ad_account = models.ForeignKey(AdAccount, on_delete=models.CASCADE, related_name="campaigns")
    campaign_id = models.CharField(max_length=40)
    name = models.CharField(max_length=300)
    objective = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=20, blank=True)
    effective_status = models.CharField(max_length=40, blank=True)
    daily_budget = models.DecimalField("orçamento diário", max_digits=12, decimal_places=2, null=True, blank=True)
    lifetime_budget = models.DecimalField("orçamento total", max_digits=12, decimal_places=2, null=True, blank=True)
    budget_on_adset = models.BooleanField(default=False)
    start_time = models.DateTimeField(null=True, blank=True)
    stop_time = models.DateTimeField(null=True, blank=True)
    created_by_axion = models.BooleanField(default=False)
    source_media_id = models.CharField("post impulsionado", max_length=64, blank=True)
    publication = models.ForeignKey("publications.Publication", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="ad_campaigns")
    last_synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ad_account", "campaign_id"], name="campanha_anuncio_unica")]
        ordering = ["-start_time", "-created_at"]

    def __str__(self):
        return self.name

    @property
    def objective_label(self):
        return self.OBJECTIVES.get(self.objective, self.objective or "—")

    @property
    def is_active(self):
        return self.status == "ACTIVE"


class AdInsightDaily(models.Model):
    campaign = models.ForeignKey(AdCampaign, on_delete=models.CASCADE, related_name="daily")
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="+")
    date = models.DateField()
    spend = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    impressions = models.PositiveIntegerField(default=0)
    reach = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)
    results = models.PositiveIntegerField("resultados", default=0)
    actions = models.JSONField(default=dict, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["campaign", "date"], name="insight_anuncio_dia_unico")]
        ordering = ["date"]
