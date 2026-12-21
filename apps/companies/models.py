import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.core.utils import random_token, sha256

from .roles import ROLE_CHOICES


class Company(TimeStampedModel):
    STATUS_ACTIVE = "ATIVA"
    STATUS_TRIAL = "TESTE"
    STATUS_SUSPENDED = "SUSPENSA"
    STATUS_CANCELED = "CANCELADA"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Ativa"),
        (STATUS_TRIAL, "Em teste"),
        (STATUS_SUSPENDED, "Suspensa"),
        (STATUS_CANCELED, "Cancelada"),
    ]

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    legal_name = models.CharField("razão social", max_length=200, blank=True)
    trade_name = models.CharField("nome fantasia", max_length=150)
    slug = models.SlugField(unique=True)
    document = models.CharField("CPF/CNPJ", max_length=20, blank=True)
    email = models.EmailField("e-mail", blank=True)
    phone = models.CharField("telefone", max_length=30, blank=True)
    whatsapp = models.CharField("WhatsApp", max_length=30, blank=True)
    address = models.CharField("endereço", max_length=255, blank=True)
    city = models.CharField("cidade", max_length=100, blank=True)
    state = models.CharField("UF", max_length=2, blank=True)
    segment = models.CharField("segmento", max_length=120, blank=True)
    website = models.URLField("site", blank=True)
    responsible_name = models.CharField("responsável", max_length=150, blank=True)
    timezone = models.CharField("fuso horário", max_length=64, default=settings.DEFAULT_COMPANY_TIMEZONE)
    status = models.CharField("status", max_length=12, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    plan = models.ForeignKey("subscriptions.Plan", verbose_name="plano", null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="companies")
    due_date = models.DateField("vencimento", null=True, blank=True)
    require_approval = models.BooleanField("exigir aprovação antes de agendar", default=False)

    # Identidade visual
    logo = models.ImageField("logotipo", upload_to="brand/", blank=True)
    primary_color = models.CharField("cor primária", max_length=7, default="#7C3AED")
    secondary_color = models.CharField("cor secundária", max_length=7, default="#2563EB")
    accent_color = models.CharField("cor de destaque", max_length=7, default="#10B981")
    dark_color = models.CharField("cor escura", max_length=7, default="#0F172A")
    light_color = models.CharField("cor clara", max_length=7, default="#F8FAFC")
    heading_font = models.CharField("fonte de títulos", max_length=80, default="Montserrat")
    body_font = models.CharField("fonte de textos", max_length=80, default="Inter")
    brand_voice = models.TextField("tom de voz da marca", blank=True,
                                   help_text="Usado pela IA para gerar conteúdos alinhados à marca.")
    default_hashtags = models.TextField("hashtags padrão", blank=True)

    class Meta:
        verbose_name = "empresa"
        verbose_name_plural = "empresas"
        ordering = ["trade_name"]

    def __str__(self):
        return self.trade_name

    @property
    def is_operational(self):
        return self.status in (self.STATUS_ACTIVE, self.STATUS_TRIAL)

    @property
    def storage_limit_bytes(self):
        mb = self.plan.storage_mb if self.plan else settings.DEFAULT_STORAGE_LIMIT_MB
        return mb * 1024 * 1024


class Membership(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField("papel", max_length=20, choices=ROLE_CHOICES)
    is_active = models.BooleanField("ativo", default=True)
    approval_accounts = models.ManyToManyField(
        "social_accounts.SocialAccount", blank=True, related_name="approvers",
        verbose_name="Instagram que pode aprovar",
        help_text="Deixe tudo desmarcado para aprovar publicações de todas as contas. Vale para aprovadores e "
                  "clientes: eles só veem e aprovam publicações das contas marcadas.")

    class Meta:
        unique_together = [("user", "company")]
        verbose_name = "vínculo"
        verbose_name_plural = "vínculos"

    def __str__(self):
        return f"{self.user} @ {self.company} ({self.get_role_display()})"


class Invitation(TimeStampedModel):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField("e-mail")
    role = models.CharField("papel", max_length=20, choices=ROLE_CHOICES)
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
                                   related_name="+")
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    @classmethod
    def create(cls, company, email, role, invited_by, days=7):
        token = random_token()
        inv = cls.objects.create(
            company=company, email=email.lower(), role=role, invited_by=invited_by,
            token_hash=sha256(token), expires_at=timezone.now() + timedelta(days=days),
        )
        return inv, token

    @property
    def is_valid(self):
        return self.accepted_at is None and self.expires_at > timezone.now()


class CompanyDeletionRecord(models.Model):
    """Comprovante mínimo de exclusão de empresa (LGPD art. 16: guarda só o exigido por lei — dados fiscais)."""

    company_name = models.CharField(max_length=200)
    document = models.CharField("CPF/CNPJ", max_length=20, blank=True)
    requested_by_email = models.EmailField(blank=True)
    requested_by_master = models.BooleanField(default=False)
    reason = models.CharField(max_length=300, blank=True)
    counts = models.JSONField(default=dict, blank=True)
    fiscal = models.JSONField("faturas (guarda fiscal de 5 anos)", default=list, blank=True)
    deleted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-deleted_at"]
        verbose_name = "registro de exclusão de empresa"

    def __str__(self):
        return f"{self.company_name} ({self.deleted_at:%d/%m/%Y})"
