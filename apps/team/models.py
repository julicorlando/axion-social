"""Time de marketing com agentes de IA: ficha do negócio, campanhas e peças prontas para aprovar."""
import secrets

from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel

# Os 12 agentes (chave, nome, ícone lucide, o que faz)
AGENTS = [
    ("diretor", "Diretor", "clipboard-list", "Faz as 5 perguntas e monta a ficha do negócio"),
    ("espiao", "Espião", "scan-eye", "Acha os posts campeões dos concorrentes"),
    ("estrategista", "Estrategista", "target", "Define objetivo, formato e os melhores horários"),
    ("copywriter", "Copywriter", "pen-line", "Escreve roteiro, 3 começos, legenda, anúncio e e-mail"),
    ("motion", "Motion", "clapperboard", "Faz Reels só com animação e narração"),
    ("editor", "Editor de vídeo", "scissors", "Transforma gravação crua em Reels: cortes, legenda, som"),
    ("social", "Social Media", "calendar-check", "Monta as publicações e agenda nos melhores horários"),
    ("carrossel", "Carrossel", "gallery-horizontal", "Monta o carrossel com a identidade da marca"),
    ("pagina", "Página", "layout-template", "Cria a página da campanha"),
    ("trafego", "Tráfego", "rocket", "Impulsiona o post campeão (precisa da permissão de anúncios)"),
    ("comercial", "Comercial", "messages-square", "Sugere respostas para comentários e conversas"),
    ("ti", "Cara da TI", "shield-check", "Confere conexões, permissões e falhas"),
]


class BusinessBrief(TimeStampedModel):
    """Ficha do negócio: respostas às 5 perguntas do Diretor, usadas por todos os agentes.

    Uma ficha geral da empresa (``social_account`` vazio) e, opcionalmente, uma por conta do Instagram.
    A ficha da conta vale para as campanhas e o atendimento dela; sem ela, vale a geral.
    """

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="business_briefs")
    social_account = models.ForeignKey("social_accounts.SocialAccount", null=True, blank=True, on_delete=models.CASCADE,
                                       related_name="business_briefs")
    sells = models.TextField("o que você vende", blank=True,
                             help_text="Produtos ou serviços, faixa de preço e o que mais sai.")
    buyers = models.TextField("como seus clientes compram", blank=True,
                              help_text="Quem compra, onde (loja, WhatsApp, site) e o que faz decidir.")
    assets = models.TextField("o que você já tem", blank=True,
                              help_text="Fotos, vídeos, depoimentos, promoções, prêmios, estrutura…")
    voice_tone = models.CharField("tom", max_length=120, blank=True, help_text="Ex.: direto, acolhedor, divertido")
    voice_rhythm = models.CharField("ritmo", max_length=120, blank=True, help_text="Ex.: frases curtas e rápidas")
    voice_words = models.TextField("palavras e expressões suas", blank=True,
                                   help_text="Jeitos de falar que são a cara da marca.")
    forbidden = models.TextField("o que não pode dizer", blank=True,
                                 help_text="Promessas, gírias, preços, nomes de concorrentes, termos proibidos…")
    auto_drafts = models.BooleanField("Comercial prepara respostas sozinho", default=True,
                                      help_text="A cada mensagem nova no direct, o Comercial deixa uma resposta pronta "
                                                "para você revisar e enviar.")
    updated_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        verbose_name = "ficha do negócio"
        constraints = [
            models.UniqueConstraint(fields=["company", "social_account"], name="team_brief_por_conta"),
            models.UniqueConstraint(fields=["company"], condition=models.Q(social_account__isnull=True),
                                    name="team_brief_geral"),
        ]

    @property
    def answered(self):
        return sum(bool((v or "").strip()) for v in (
            self.sells, self.buyers, self.assets, self.voice_tone or self.voice_rhythm or self.voice_words,
            self.forbidden))

    @property
    def complete(self):
        return self.answered == 5

    def as_prompt(self):
        lines = []
        for label, value in (("O que vende", self.sells), ("Como os clientes compram", self.buyers),
                             ("O que a marca já tem", self.assets), ("Tom", self.voice_tone),
                             ("Ritmo", self.voice_rhythm), ("Palavras da marca", self.voice_words),
                             ("NUNCA dizer", self.forbidden)):
            if (value or "").strip():
                lines.append(f"- {label}: {value.strip()}")
        return "Ficha do negócio:\n" + "\n".join(lines) if lines else ""


class TeamCampaign(TimeStampedModel):
    class Stage(models.TextChoices):
        ESPIAO = "espiao", "Espião"
        ROTEIRO = "roteiro", "Escolher começo"
        PRODUCAO = "producao", "Produção"
        APROVACAO = "aprovacao", "Aprovação"
        PRONTO = "pronto", "Pronto pra publicar"

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="team_campaigns")
    social_account = models.ForeignKey("social_accounts.SocialAccount", null=True, blank=True,
                                       on_delete=models.SET_NULL, related_name="team_campaigns")
    title = models.CharField("nome da campanha", max_length=150)
    goal = models.TextField("objetivo", help_text="Ex.: vender o combo de Natal, encher a agenda de janeiro…")
    stage = models.CharField(max_length=12, choices=Stage.choices, default=Stage.ESPIAO)
    champions = models.JSONField("posts campeões", default=list, blank=True)
    research = models.TextField("o que os campeões ensinam", blank=True)
    hooks = models.JSONField("três começos", default=list, blank=True)
    chosen_hook = models.PositiveSmallIntegerField(null=True, blank=True)
    texts = models.JSONField("textos", default=dict, blank=True)
    strategy = models.JSONField("estratégia", default=dict, blank=True)
    page_slug = models.SlugField(max_length=40, unique=True, blank=True, null=True)
    page_published = models.BooleanField("página publicada", default=False)
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    last_error = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "campanha do time"

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.page_slug:
            self.page_slug = secrets.token_urlsafe(9).replace("_", "").replace("-", "")[:12].lower()
        super().save(*args, **kwargs)

    @property
    def hook(self):
        if self.chosen_hook is not None and self.chosen_hook < len(self.hooks):
            return self.hooks[self.chosen_hook]
        return None


class CampaignPiece(TimeStampedModel):
    class Kind(models.TextChoices):
        MOTION = "motion", "Reels animado"
        EDITADO = "editado", "Reels editado"
        POST = "post", "Post"
        CARROSSEL = "carrossel", "Carrossel"
        PAGINA = "pagina", "Página"
        ANUNCIO = "anuncio", "Anúncio"
        EMAIL = "email", "E-mail"

    class Status(models.TextChoices):
        PENDENTE = "pendente", "Aguardando"
        GERANDO = "gerando", "Gerando"
        PRONTO = "pronto", "Pronto para aprovar"
        APROVADO = "aprovado", "Aprovado"
        AJUSTAR = "ajustar", "Pediram ajuste"
        ERRO = "erro", "Erro"

    AGENT = {"motion": "motion", "editado": "editor", "post": "social", "carrossel": "carrossel",
             "pagina": "pagina", "anuncio": "trafego", "email": "copywriter"}

    campaign = models.ForeignKey(TeamCampaign, on_delete=models.CASCADE, related_name="pieces")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDENTE)
    source_asset = models.ForeignKey("media_library.MediaAsset", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="vídeo gravado")
    assets = models.ManyToManyField("media_library.MediaAsset", blank=True, related_name="team_pieces")
    publication = models.ForeignKey("publications.Publication", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="team_pieces")
    data = models.JSONField(default=dict, blank=True)
    feedback = models.TextField(blank=True)
    error = models.CharField(max_length=500, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} · {self.campaign}"

    def mark(self, status, **fields):
        self.status = status
        if status in (self.Status.PRONTO, self.Status.ERRO):
            self.finished_at = timezone.now()
        for k, v in fields.items():
            setattr(self, k, v)
        self.save()


class CampaignLead(TimeStampedModel):
    """Contato deixado no formulário da página da campanha."""

    class Status(models.TextChoices):
        NOVO = "novo", "Novo"
        CONTATADO = "contatado", "Em contato"
        CLIENTE = "cliente", "Virou cliente"
        PERDIDO = "perdido", "Não fechou"

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="campaign_leads")
    campaign = models.ForeignKey(TeamCampaign, null=True, on_delete=models.SET_NULL, related_name="leads")
    name = models.CharField("nome", max_length=120)
    phone = models.CharField("WhatsApp", max_length=30)
    email = models.EmailField("e-mail", blank=True)
    message = models.TextField("mensagem", blank=True, max_length=1000)
    consent = models.BooleanField(default=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NOVO)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "contato da campanha"

    def __str__(self):
        return self.name

    @property
    def whatsapp_url(self):
        import re

        digits = re.sub(r"\D", "", self.phone)
        if digits and not digits.startswith("55") and len(digits) <= 11:
            digits = "55" + digits
        return f"https://wa.me/{digits}" if digits else ""


class SalesDraft(TimeStampedModel):
    """Resposta preparada pelo Comercial para um direct ou comentário; só sai com o seu ok."""

    class Status(models.TextChoices):
        PRONTA = "pronta", "Pronta"
        ENVIADA = "enviada", "Enviada"
        DESCARTADA = "descartada", "Descartada"

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="sales_drafts")
    conversation = models.ForeignKey("inbox.Conversation", null=True, blank=True, on_delete=models.CASCADE,
                                     related_name="sales_drafts")
    comment = models.ForeignKey("inbox.InstagramComment", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="sales_drafts")
    text = models.TextField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PRONTA)
    sent_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]
