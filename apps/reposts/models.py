"""Repost de clientes: quando alguém marca a conta num story, a mídia vira um repost com a moldura da marca.

Fluxo (API oficial de mensagens da Meta):
1. A marcação chega como mensagem ``story_mention`` no direct (webhook).
2. O Axion baixa a mídia na hora (o link da Meta expira) e guarda na biblioteca.
3. Pede autorização no direct, dentro da janela de 24 h aberta pela própria marcação.
4. A pessoa responde "sim": o Axion monta o story de repost com a moldura e os créditos e manda para aprovação.
"""
from django.db import models

from apps.core.models import TimeStampedModel

DEFAULT_REQUEST = ("Oi, @{usuario}! Amamos a sua marcação 💕 Podemos repostar no nosso perfil, com os créditos "
                   "para você? Responda SIM para autorizar.")
DEFAULT_THANKS = "Obrigada, @{usuario}! Em breve seu story aparece aqui no nosso perfil ✨"
DEFAULT_DECLINED = "Tudo bem, @{usuario}! Obrigada pelo carinho 💕"


class RepostSettings(TimeStampedModel):
    social_account = models.OneToOneField("social_accounts.SocialAccount", on_delete=models.CASCADE,
                                          related_name="repost_settings")
    active = models.BooleanField("captar marcações em stories", default=True)
    auto_request = models.BooleanField("pedir autorização automaticamente no direct", default=True)
    auto_create = models.BooleanField("montar o repost e enviar para aprovação ao receber o SIM", default=True)
    request_text = models.TextField("mensagem pedindo autorização", default=DEFAULT_REQUEST,
                                    help_text="Use {usuario} para o @ da pessoa. Peça uma resposta SIM.")
    thanks_text = models.TextField("resposta ao SIM", default=DEFAULT_THANKS, blank=True)
    declined_text = models.TextField("resposta ao NÃO", default=DEFAULT_DECLINED, blank=True)
    frame = models.ForeignKey("media_library.MediaAsset", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+", verbose_name="fundo/moldura (1080×1920)",
                              help_text="Imagem da biblioteca usada atrás da foto. Sem fundo, usa as cores da marca.")
    logo = models.ForeignKey("media_library.MediaAsset", null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="+", verbose_name="logo (PNG)")
    text_color = models.CharField("cor do texto", max_length=7, default="#7A2238")
    accent_color = models.CharField("cor de destaque", max_length=7, default="#C49B58")
    credit_text = models.CharField("texto de crédito", max_length=80, default="Foto de @{usuario}")

    class Meta:
        verbose_name = "configuração de repost"

    def render(self, template, username):
        return (template or "").replace("{usuario}", username or "").replace("@@", "@").strip()


class ClientRepost(TimeStampedModel):
    NEW = "NOVA"
    REQUESTED = "PEDIDO_ENVIADO"
    AUTHORIZED = "AUTORIZADA"
    DECLINED = "RECUSADA"
    CREATED = "CRIADA"
    DISCARDED = "DESCARTADA"
    STATUS_CHOICES = [
        (NEW, "Nova marcação"), (REQUESTED, "Aguardando autorização"), (AUTHORIZED, "Autorizada"),
        (DECLINED, "Recusada"), (CREATED, "Repost criado"), (DISCARDED, "Descartada"),
    ]

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="client_reposts")
    social_account = models.ForeignKey("social_accounts.SocialAccount", on_delete=models.CASCADE,
                                       related_name="client_reposts")
    conversation = models.ForeignKey("inbox.Conversation", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="reposts")
    participant_id = models.CharField(max_length=64)
    participant_username = models.CharField(max_length=100, blank=True)
    message_id = models.CharField(max_length=200)
    media_url = models.URLField(max_length=2000, blank=True)
    asset = models.ForeignKey("media_library.MediaAsset", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+")
    publication = models.ForeignKey("publications.Publication", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=NEW)
    requested_at = models.DateTimeField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    answer = models.CharField(max_length=300, blank=True)
    error = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["social_account", "message_id"], name="repost_unico_por_msg")]
        verbose_name = "repost de cliente"
        verbose_name_plural = "reposts de clientes"

    def __str__(self):
        return f"Marcação de @{self.participant_username or self.participant_id}"

    @property
    def handle(self):
        return self.participant_username or "cliente"

    @property
    def is_open(self):
        return self.status in (self.NEW, self.REQUESTED, self.AUTHORIZED)
