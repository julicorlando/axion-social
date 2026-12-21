from datetime import timedelta

from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class InstagramComment(models.Model):
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="ig_comments")
    social_account = models.ForeignKey("social_accounts.SocialAccount", on_delete=models.CASCADE,
                                       related_name="comments")
    comment_id = models.CharField(max_length=64)
    media_id = models.CharField(max_length=64, blank=True)
    parent_id = models.CharField(max_length=64, blank=True)
    username = models.CharField(max_length=100, blank=True)
    text = models.TextField(blank=True)
    commented_at = models.DateTimeField(null=True, blank=True)
    is_hidden = models.BooleanField(default=False)
    is_own = models.BooleanField(default=False)
    replied = models.BooleanField(default=False)
    received_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("social_account", "comment_id")]
        ordering = ["-commented_at", "-received_at"]


class QuickReply(TimeStampedModel):
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="quick_replies")
    title = models.CharField("atalho", max_length=80)
    text = models.TextField("resposta")

    class Meta:
        ordering = ["title"]


class Conversation(models.Model):
    """Conversa de mensagens diretas do Instagram (API oficial de mensagens)."""

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="dm_conversations")
    social_account = models.ForeignKey("social_accounts.SocialAccount", on_delete=models.CASCADE,
                                       related_name="conversations")
    STAGES = [("NOVO", "Novo"), ("ATENDIMENTO", "Em atendimento"), ("AGUARDANDO", "Aguardando"),
              ("RESOLVIDO", "Resolvido")]
    stage = models.CharField(max_length=12, choices=STAGES, default="NOVO")
    assigned_to = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="assigned_conversations")
    label = models.CharField(max_length=80, blank=True)
    thread_id = models.CharField(max_length=120, blank=True)
    participant_id = models.CharField("IGSID do contato", max_length=64)
    participant_username = models.CharField(max_length=100, blank=True)
    last_message_at = models.DateTimeField(null=True, blank=True)
    last_inbound_at = models.DateTimeField(null=True, blank=True)
    unread = models.PositiveIntegerField(default=0)
    snippet = models.CharField(max_length=200, blank=True)

    class Meta:
        unique_together = [("social_account", "participant_id")]
        ordering = ["-last_message_at"]

    def __str__(self):
        return f"@{self.participant_username or self.participant_id}"

    @property
    def window_open(self):
        """A Meta só permite responder até 24 h após a última mensagem do contato."""
        return bool(self.last_inbound_at and timezone.now() - self.last_inbound_at < timedelta(hours=24))


class DirectMessage(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    message_id = models.CharField(max_length=200, blank=True)
    from_me = models.BooleanField(default=False)
    text = models.TextField(blank=True)
    attachment_url = models.URLField(max_length=1000, blank=True)
    sent_at = models.DateTimeField(default=timezone.now)
    automated = models.BooleanField(default=False)

    class Meta:
        ordering = ["sent_at"]
        constraints = [models.UniqueConstraint(fields=["conversation", "message_id"], name="dm_unique_message",
                                               condition=~models.Q(message_id=""))]


class AutoReplyRule(TimeStampedModel):
    TRIGGER_DM = "DM"
    TRIGGER_COMMENT = "COMENTARIO"
    TRIGGERS = [(TRIGGER_DM, "Mensagem direta"), (TRIGGER_COMMENT, "Comentário → direct")]
    MATCH_CONTAINS = "CONTEM"
    MATCH_EXACT = "EXATO"
    MATCH_ANY = "QUALQUER"
    MATCHES = [(MATCH_CONTAINS, "Contém a palavra"), (MATCH_EXACT, "Mensagem exata"),
               (MATCH_ANY, "Qualquer mensagem")]

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="auto_rules")
    name = models.CharField("nome", max_length=100)
    trigger = models.CharField("gatilho", max_length=12, choices=TRIGGERS, default=TRIGGER_DM)
    match = models.CharField("condição", max_length=10, choices=MATCHES, default=MATCH_CONTAINS)
    keywords = models.CharField("palavras-chave", max_length=300, blank=True,
                                help_text="Separe por vírgula. Ex.: quero, preço, agenda")
    media_id = models.CharField("somente na publicação (ID)", max_length=64, blank=True)
    dm_text = models.TextField("mensagem no direct")
    public_reply = models.CharField("resposta pública no comentário", max_length=300, blank=True,
                                    help_text="Opcional. Ex.: Te mandei no direct! 💌")
    active = models.BooleanField("ativa", default=True)
    uses = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-active", "name"]

    def __str__(self):
        return self.name

    def matches(self, text):
        t = (text or "").strip().lower()
        if self.match == self.MATCH_ANY:
            return bool(t)
        words = [w.strip().lower() for w in self.keywords.split(",") if w.strip()]
        if self.match == self.MATCH_EXACT:
            return t in words
        return any(w in t for w in words)


class AutoReplyLog(models.Model):
    rule = models.ForeignKey(AutoReplyRule, on_delete=models.CASCADE, related_name="logs")
    source_id = models.CharField(max_length=200)  # comentário ou mensagem que disparou
    recipient = models.CharField(max_length=100, blank=True)
    ok = models.BooleanField(default=True)
    error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("rule", "source_id")]
        ordering = ["-created_at"]


class CommentModeration(TimeStampedModel):
    """Moderação automática: esconde comentários que batem com as regras (o autor não percebe)."""

    company = models.OneToOneField("companies.Company", on_delete=models.CASCADE, related_name="comment_moderation")
    active = models.BooleanField("moderação automática ativa", default=False)
    blocked_words = models.TextField(
        "palavras e expressões proibidas", blank=True,
        help_text="Uma por linha (ou separadas por vírgula). Maiúsculas e acentos não importam.")
    hide_links = models.BooleanField("esconder comentários com links", default=True)
    hide_phones = models.BooleanField("esconder comentários com telefone/WhatsApp", default=False)
    hide_mentions_spam = models.BooleanField("esconder comentários com 3 ou mais @ (spam de marcação)", default=True)
    notify = models.BooleanField("avisar a equipe quando esconder", default=True)
    hidden_count = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "moderação de comentários"

    def words(self):
        import re

        return [w.strip() for w in re.split(r"[\n,;]+", self.blocked_words or "") if w.strip()]
