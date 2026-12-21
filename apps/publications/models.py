import uuid

from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class PublicationStatus(models.TextChoices):
    RASCUNHO = "RASCUNHO", "Rascunho"
    AGUARDANDO_APROVACAO = "AGUARDANDO_APROVACAO", "Aguardando aprovação"
    APROVADO = "APROVADO", "Aprovado"
    AGENDADO = "AGENDADO", "Agendado"
    PROCESSANDO = "PROCESSANDO", "Processando"
    PUBLICADO = "PUBLICADO", "Publicado"
    FALHOU = "FALHOU", "Falhou"
    CANCELADO = "CANCELADO", "Cancelado"
    AGUARDANDO_RECONCILIACAO = "AGUARDANDO_RECONCILIACAO", "Aguardando reconciliação"


class PostType(models.TextChoices):
    IMAGE = "IMAGEM", "Imagem (feed)"
    CAROUSEL = "CARROSSEL", "Carrossel"
    REELS = "REELS", "Reels"
    STORY = "STORY", "Story"


EDITABLE_STATUSES = {
    PublicationStatus.RASCUNHO, PublicationStatus.AGUARDANDO_APROVACAO, PublicationStatus.APROVADO,
    PublicationStatus.AGENDADO, PublicationStatus.FALHOU, PublicationStatus.CANCELADO,
}
RESCHEDULABLE_STATUSES = EDITABLE_STATUSES

STATUS_COLORS = {
    "RASCUNHO": "#94A3B8", "AGUARDANDO_APROVACAO": "#F59E0B", "APROVADO": "#2563EB",
    "AGENDADO": "#7C3AED", "PROCESSANDO": "#0EA5E9", "PUBLICADO": "#10B981", "FALHOU": "#EF4444",
    "CANCELADO": "#64748B", "AGUARDANDO_RECONCILIACAO": "#F97316",
}


class Publication(TimeStampedModel):
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="publications")
    social_account = models.ForeignKey("social_accounts.SocialAccount", null=True, blank=True,
                                       on_delete=models.SET_NULL, related_name="publications",
                                       verbose_name="conta social")
    campaign = models.ForeignKey("campaigns.Campaign", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="publications", verbose_name="campanha")
    title = models.CharField("título interno", max_length=150)
    caption = models.TextField("legenda", blank=True, max_length=2200)
    hashtags = models.TextField("hashtags", blank=True)
    first_comment = models.TextField("primeiro comentário", blank=True, max_length=2200)
    alt_text = models.CharField("texto alternativo", max_length=1000, blank=True)
    cover_asset = models.ForeignKey("media_library.MediaAsset", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+", verbose_name="capa do Reels")
    post_type = models.CharField("tipo", max_length=12, choices=PostType.choices, default=PostType.IMAGE)
    scheduled_at = models.DateTimeField("data/hora agendada (UTC)", null=True, blank=True, db_index=True)
    timezone = models.CharField("fuso horário", max_length=64, default="America/Recife")
    responsible = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="responsible_publications", verbose_name="responsável")
    internal_notes = models.TextField("observações internas", blank=True)
    status = models.CharField(max_length=30, choices=PublicationStatus.choices,
                              default=PublicationStatus.RASCUNHO, db_index=True)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    is_ai_generated = models.BooleanField("conteúdo gerado por IA", default=False)
    # Recursos extras da Content Publishing API
    collaborators = models.JSONField("colaboradores (collab)", default=list, blank=True,
                                     help_text="Até 3 @ convidados como coautores (feed, carrossel e Reels).")
    user_tags = models.JSONField("pessoas marcadas", default=list, blank=True)
    trial_strategy = models.CharField(
        "Reels de teste", max_length=16, blank=True,
        choices=[("", "Não, publicar normalmente"), ("MANUAL", "Sim, eu decido no app se vai para o perfil"),
                 ("SS_PERFORMANCE", "Sim, vai para o perfil sozinho se tiver bom desempenho")],
        help_text="O Reels é mostrado primeiro só para quem não segue a conta.")
    thumb_offset_ms = models.PositiveIntegerField("quadro da capa (ms)", null=True, blank=True)
    audio_name = models.CharField("nome do áudio original", max_length=100, blank=True)
    comments_enabled = models.BooleanField("permitir comentários", default=True)

    # Controle de publicação
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    lock_token = models.CharField(max_length=40, blank=True)
    container_id = models.CharField(max_length=64, blank=True)
    child_container_ids = models.JSONField(default=list, blank=True)
    container_created_at = models.DateTimeField(null=True, blank=True)
    publish_requested_at = models.DateTimeField(null=True, blank=True)
    external_id = models.CharField("ID externo", max_length=64, blank=True, db_index=True)
    permalink = models.URLField(max_length=500, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    first_comment_id = models.CharField(max_length=64, blank=True)
    last_error = models.TextField(blank=True)

    class Meta:
        ordering = ["-scheduled_at", "-created_at"]
        verbose_name = "publicação"
        verbose_name_plural = "publicações"
        constraints = [
            models.UniqueConstraint(fields=["social_account", "external_id"], condition=~models.Q(external_id=""),
                                    name="uniq_publicacao_externa"),
        ]

    def __str__(self):
        return self.title

    @property
    def full_caption(self):
        parts = [self.caption.strip()]
        if self.hashtags.strip():
            parts.append(self.hashtags.strip())
        return "\n\n".join(p for p in parts if p)

    @property
    def is_editable(self):
        return self.status in EDITABLE_STATUSES

    @property
    def status_color(self):
        return STATUS_COLORS.get(self.status, "#94A3B8")

    def ordered_media(self):
        return [pm.asset for pm in self.media_items.select_related("asset").order_by("position")]

    def local_scheduled(self):
        if not self.scheduled_at:
            return None
        from zoneinfo import ZoneInfo

        return timezone.localtime(self.scheduled_at, ZoneInfo(self.timezone))


class PublicationMedia(models.Model):
    publication = models.ForeignKey(Publication, on_delete=models.CASCADE, related_name="media_items")
    asset = models.ForeignKey("media_library.MediaAsset", on_delete=models.PROTECT, related_name="usages")
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position"]


class PublicationEvent(models.Model):
    """Histórico de alterações e eventos da publicação."""

    publication = models.ForeignKey(Publication, on_delete=models.CASCADE, related_name="events")
    user = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    event = models.CharField(max_length=40)
    from_status = models.CharField(max_length=30, blank=True)
    to_status = models.CharField(max_length=30, blank=True)
    message = models.TextField(blank=True)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class ApprovalComment(models.Model):
    publication = models.ForeignKey(Publication, on_delete=models.CASCADE, related_name="approval_comments")
    user = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    decision = models.CharField(max_length=20, choices=[("APROVADO", "Aprovado"), ("REPROVADO", "Reprovado"),
                                                        ("ALTERACAO", "Alteração solicitada")])
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
