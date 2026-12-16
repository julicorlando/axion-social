"""Recursos de crescimento: link na bio, aprovação por link, concorrentes, relatórios e integrações."""
import secrets
from datetime import timedelta

from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


def _token():
    return secrets.token_urlsafe(24)


# ------------------------------------------------------------------ link na bio
class BioPage(TimeStampedModel):
    company = models.OneToOneField("companies.Company", on_delete=models.CASCADE, related_name="bio_page")
    slug = models.SlugField("endereço", unique=True, help_text="Fica em /bio/<endereço>/")
    title = models.CharField("título", max_length=80)
    subtitle = models.CharField("descrição", max_length=200, blank=True)
    button_color = models.CharField("cor dos botões", max_length=7, default="#7C3AED")
    background = models.CharField("fundo", max_length=10, choices=[("escuro", "Escuro"), ("claro", "Claro")],
                                  default="escuro")
    active = models.BooleanField("publicada", default=True)
    views = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.title


class BioLink(models.Model):
    page = models.ForeignKey(BioPage, on_delete=models.CASCADE, related_name="links")
    label = models.CharField("texto do botão", max_length=80)
    url = models.URLField("link", max_length=500)
    icon = models.CharField("ícone", max_length=40, blank=True, default="link")
    highlight = models.BooleanField("destacar", default=False)
    position = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)
    clicks = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.label


class BioClick(models.Model):
    link = models.ForeignKey(BioLink, on_delete=models.CASCADE, related_name="click_log")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    referrer = models.CharField(max_length=60, blank=True)


# ------------------------------------------------------------- aprovação por link
class ApprovalLink(models.Model):
    publication = models.ForeignKey("publications.Publication", on_delete=models.CASCADE,
                                    related_name="approval_links")
    token = models.CharField(max_length=64, unique=True, default=_token)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    decision = models.CharField(max_length=20, blank=True)
    reviewer_name = models.CharField(max_length=100, blank=True)

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timedelta(days=7)
        super().save(*args, **kwargs)

    @property
    def is_valid(self):
        return self.used_at is None and self.expires_at > timezone.now()


# ------------------------------------------------------------------ concorrentes
class Competitor(TimeStampedModel):
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="competitors")
    username = models.CharField("@ do perfil", max_length=60)
    name = models.CharField(max_length=150, blank=True)
    picture_url = models.URLField(max_length=1000, blank=True)
    biography = models.TextField(blank=True)
    last_error = models.CharField(max_length=300, blank=True)

    class Meta:
        unique_together = [("company", "username")]
        ordering = ["username"]

    def __str__(self):
        return f"@{self.username}"

    @property
    def latest(self):
        return self.snapshots.order_by("-date").first()


class CompetitorSnapshot(models.Model):
    competitor = models.ForeignKey(Competitor, on_delete=models.CASCADE, related_name="snapshots")
    date = models.DateField()
    followers = models.PositiveIntegerField(null=True, blank=True)
    media_count = models.PositiveIntegerField(null=True, blank=True)
    posts_30d = models.PositiveIntegerField(null=True, blank=True)
    avg_likes = models.FloatField(null=True, blank=True)
    avg_comments = models.FloatField(null=True, blank=True)
    top_posts = models.JSONField(default=list, blank=True)

    class Meta:
        unique_together = [("competitor", "date")]
        ordering = ["-date"]

    @property
    def engagement_rate(self):
        if self.followers and self.avg_likes is not None:
            return round(((self.avg_likes or 0) + (self.avg_comments or 0)) * 100 / self.followers, 2)
        return None


# ---------------------------------------------------------------- relatório mensal
class ReportSettings(models.Model):
    company = models.OneToOneField("companies.Company", on_delete=models.CASCADE, related_name="report_settings")
    recipients = models.TextField("destinatários", blank=True, help_text="Um e-mail por linha.")
    active = models.BooleanField("enviar todo dia 1º", default=False)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True)

    def emails(self):
        return [e.strip() for e in self.recipients.replace(",", "\n").splitlines() if "@" in e]


# -------------------------------------------------------------------- integrações
class IntegrationEvent(models.Model):
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="integration_events")
    source = models.CharField(max_length=30, default="applanner")
    kind = models.CharField(max_length=40)
    payload = models.JSONField(default=dict)
    publication = models.ForeignKey("publications.Publication", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class IntegrationSettings(models.Model):
    company = models.OneToOneField("companies.Company", on_delete=models.CASCADE,
                                   related_name="integration_settings")
    auto_submit = models.BooleanField("enviar direto para aprovação", default=True)
    niche = models.CharField("nicho das artes", max_length=20, default="geral",
                             choices=[("geral", "Geral"), ("barbearia", "Barbearia"),
                                      ("odontologia", "Odontologia"), ("automotiva", "Estética automotiva")])
    cta_detail = models.CharField("rodapé do story", max_length=120, default="Agende pelo link na bio")


# ------------------------------------------------------------- análise de perfil
class ProfileAudit(models.Model):
    STATUS_PENDING, STATUS_DONE, STATUS_ERROR = "PROCESSANDO", "PRONTO", "ERRO"
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="profile_audits")
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    username = models.CharField("@ do perfil", max_length=60)
    niche = models.CharField("segmento do cliente", max_length=120, blank=True)
    goal = models.CharField("o que você quer vender", max_length=300, blank=True)
    status = models.CharField(max_length=12, default=STATUS_PENDING)
    audit_attempts = models.PositiveSmallIntegerField(default=0)
    audit_started = models.DateTimeField(null=True, blank=True)
    profile = models.JSONField(default=dict, blank=True)
    metrics = models.JSONField(default=dict, blank=True)
    findings = models.JSONField(default=list, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    ai_text = models.TextField(blank=True)
    ai_error = models.CharField(max_length=500, blank=True)
    error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Análise @{self.username}"
