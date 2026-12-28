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
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="bio_pages")
    social_account = models.ForeignKey("social_accounts.SocialAccount", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="bio_pages", verbose_name="conta do Instagram")
    slug = models.SlugField("endereço", unique=True, help_text="Fica em /bio/<endereço>/")
    title = models.CharField("título", max_length=80)
    subtitle = models.CharField("descrição", max_length=200, blank=True)
    button_color = models.CharField("cor dos botões", max_length=7, default="#7C3AED")
    background = models.CharField("fundo", max_length=10, choices=[("escuro", "Escuro"), ("claro", "Claro")],
                                  default="escuro")
    active = models.BooleanField("publicada", default=True)
    views = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "social_account"], name="bio_unica_por_conta")]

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
    social_account = models.ForeignKey("social_accounts.SocialAccount", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="competitors",
                                       help_text="Conta do Instagram que concorre com este perfil (vazio: todas).")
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
                             choices=[("geral", "Cores da marca"), ("barbearia", "Barbearia"),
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
    queued_at = models.DateTimeField(default=timezone.now)
    elapsed_seconds = models.PositiveIntegerField(default=0)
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

    @property
    def elapsed(self):
        seconds = self.elapsed_seconds
        if self.status == self.STATUS_PENDING:
            seconds += max(0, int((timezone.now() - self.queued_at).total_seconds()))
        elif self.status not in ("PAUSADA", "CANCELADA") and self.finished_at:
            seconds += max(0, int((self.finished_at - self.queued_at).total_seconds()))
        return "%02d:%02d" % divmod(seconds, 60)

    @property
    def stage(self):
        if self.status != self.STATUS_PENDING:
            return {"PRONTO": "Concluído" if not self.ai_error else "Parcial", "ERRO": "Erro",
                    "PAUSADA": "Pausada", "CANCELADA": "Cancelada"}.get(self.status, self.status)
        if not self.audit_started:
            return "Aguardando"
        return "Gerando diagnóstico" if self.metrics else "Coletando dados"

    @property
    def position(self):
        if self.status != self.STATUS_PENDING:
            return None
        if self.audit_started:
            return 1
        return 1 + ProfileAudit.objects.filter(status=self.STATUS_PENDING).filter(
            models.Q(audit_started__isnull=False) | models.Q(queued_at__lt=self.queued_at) |
            models.Q(queued_at=self.queued_at, pk__lt=self.pk)).count()

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(models.functions.Lower("username"), "company",
                                    condition=models.Q(status__in=["PROCESSANDO", "PAUSADA"]),
                                    name="growth_one_open_handle"),
        ]

    def __str__(self):
        return f"Análise @{self.username}"


class AuditSlot(models.Model):
    """Uma reserva global, inclusive entre workers diferentes."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    owner = models.CharField(max_length=64, blank=True)
    expires = models.DateTimeField(null=True)


class MonthlyGoal(models.Model):
    """Meta por conta e mês, sem misturar seguidores de contas diferentes."""
    social_account = models.ForeignKey("social_accounts.SocialAccount", on_delete=models.CASCADE,
                                       related_name="monthly_goals")
    month = models.DateField()
    followers_target = models.PositiveIntegerField(default=0)
    posts_target = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("social_account", "month")]


class ProfileOpportunity(models.Model):
    """Oportunidade comercial de um diagnóstico; não cadastra contatos do Direct."""
    STAGES = [("NOVO", "Novo"), ("PROPOSTA", "Proposta"), ("NEGOCIACAO", "Negociação"),
              ("GANHO", "Ganho"), ("PERDIDO", "Perdido")]
    audit = models.OneToOneField(ProfileAudit, on_delete=models.CASCADE, related_name="opportunity")
    stage = models.CharField(max_length=12, choices=STAGES, default="NOVO")
    proposal = models.TextField(blank=True, max_length=5000)
    value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
