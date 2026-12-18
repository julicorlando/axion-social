"""Link na bio público ("Axion Links"): qualquer pessoa cria sua página em /l/<endereço>/.

Separado do Link na bio das empresas (apps.growth). Plano Grátis exibe anúncios definidos pelo
master; o Premium (assinatura mensal no Mercado Pago) remove os anúncios.
"""
import re
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator, URLValidator
from django.db import models
from django.utils import timezone

from apps.core.crypto import EncryptedTextField
from apps.core.models import TimeStampedModel

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{1,28})[a-z0-9]$")
RESERVED = {
    "admin", "administrador", "master", "painel", "criar", "entrar", "login", "sair", "api", "axion", "suporte",
    "premium", "planos", "anuncio", "anuncios", "mercadopago", "webhook", "termos", "privacidade", "ajuda",
    "static", "media", "midias", "applanner", "conta", "configuracoes", "links", "bio",
}


def validate_link_slug(value):
    if not SLUG_RE.match(value or ""):
        raise ValidationError("Use de 3 a 30 caracteres: letras minúsculas, números, ponto, hífen ou _.")
    if value in RESERVED:
        raise ValidationError("Este endereço é reservado. Escolha outro.")


hex_color = RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Use uma cor no formato #RRGGBB.")


def validate_web_url(value):
    URLValidator(schemes=["http", "https"])(value)


def _ext(filename):
    return "gif" if str(filename).lower().endswith(".gif") else "jpg"


def avatar_upload_to(instance, filename):
    return f"links/{instance.slug}/avatar-{timezone.now():%Y%m%d%H%M%S}.{_ext(filename)}"


def ad_upload_to(instance, filename):
    return f"links/anuncios/{timezone.now():%Y/%m}/{timezone.now():%d%H%M%S%f}.{_ext(filename)}"


def item_upload_to(instance, filename):
    return f"links/{instance.profile.slug}/itens/{timezone.now():%Y%m%d%H%M%S%f}.{_ext(filename)}"


THEMES = {
    # chave: (rótulo, fundo CSS, cor do texto, fundo do botão, texto do botão)
    "noite": ("Noite", "linear-gradient(160deg,#0f172a,#1e1b4b)", "#ffffff", "rgba(255,255,255,.1)", "#ffffff"),
    "rose": ("Rosê", "linear-gradient(170deg,#f6d5dc,#fdf4ef)", "#7a2238", "#ffffff", "#7a2238"),
    "areia": ("Areia", "linear-gradient(170deg,#f5ede1,#fffaf3)", "#4a3728", "#ffffff", "#4a3728"),
    "oceano": ("Oceano", "linear-gradient(160deg,#0e7490,#1e3a8a)", "#ffffff", "rgba(255,255,255,.14)", "#ffffff"),
    "menta": ("Menta", "linear-gradient(170deg,#d1fae5,#f0fdf4)", "#065f46", "#ffffff", "#065f46"),
    "claro": ("Claro", "#f8fafc", "#0f172a", "#ffffff", "#0f172a"),
}
BUTTON_STYLES = [("pilula", "Pílula"), ("arredondado", "Arredondado"), ("reto", "Reto"), ("contorno", "Contorno")]
ICONS = [
    ("link", "Link"), ("calendar-check", "Agendamento"), ("message-circle", "WhatsApp"), ("instagram", "Instagram"),
    ("globe", "Site"), ("shopping-bag", "Loja"), ("map-pin", "Endereço"), ("star", "Destaque"), ("play", "Vídeo"),
    ("gift", "Promoção"), ("music", "Música"), ("mail", "E-mail"), ("phone", "Telefone"), ("youtube", "YouTube"),
]


class LinkProfile(TimeStampedModel):
    PLAN_FREE = "GRATIS"
    PLAN_PREMIUM = "PREMIUM"
    PLAN_CHOICES = [(PLAN_FREE, "Grátis"), (PLAN_PREMIUM, "Premium")]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="link_profile")
    slug = models.CharField("endereço", max_length=30, unique=True, validators=[validate_link_slug],
                            help_text="Sua página fica em /l/<endereço>/")
    title = models.CharField("nome na página", max_length=60)
    bio = models.CharField("descrição", max_length=160, blank=True)
    avatar = models.ImageField("foto", upload_to=avatar_upload_to, blank=True, help_text="JPG, PNG ou GIF animado (até 4 MB).")
    theme = models.CharField("tema", max_length=12, default="noite", choices=[(k, v[0]) for k, v in THEMES.items()])
    button_style = models.CharField("estilo dos botões", max_length=12, default="pilula", choices=BUTTON_STYLES)
    accent_color = models.CharField("cor de destaque", max_length=7, default="#7C3AED", validators=[hex_color])
    instagram = models.CharField("@ do Instagram", max_length=40, blank=True)
    plan = models.CharField(max_length=10, choices=PLAN_CHOICES, default=PLAN_FREE)
    premium_until = models.DateTimeField("Premium até", null=True, blank=True)
    premium_manual = models.BooleanField("Premium concedido pelo master", default=False)
    is_suspended = models.BooleanField("suspensa", default=False)
    suspended_reason = models.CharField(max_length=200, blank=True)
    views = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "página de links"
        verbose_name_plural = "páginas de links"

    def __str__(self):
        return f"/l/{self.slug}"

    @property
    def is_premium(self):
        if self.plan != self.PLAN_PREMIUM:
            return False
        return self.premium_until is None or self.premium_until > timezone.now()

    @property
    def is_verified(self):
        """Selo de verificado: quem assina o Premium (ou recebeu Premium do master)."""
        return self.is_premium

    @property
    def show_ads(self):
        return not self.is_premium

    @property
    def theme_data(self):
        t = THEMES.get(self.theme) or THEMES["noite"]
        return {"label": t[0], "background": t[1], "text": t[2], "button_bg": t[3], "button_text": t[4]}

    def clean(self):
        if self.instagram:
            self.instagram = self.instagram.strip().lstrip("@")[:40]


class LinkItem(models.Model):
    profile = models.ForeignKey(LinkProfile, on_delete=models.CASCADE, related_name="items")
    label = models.CharField("texto do botão", max_length=80)
    url = models.CharField("link", max_length=500, validators=[validate_web_url])
    icon = models.CharField("ícone", max_length=30, default="link", choices=ICONS)
    highlight = models.BooleanField("destacar", default=False)
    image = models.ImageField("imagem ou GIF (opcional)", upload_to=item_upload_to, blank=True,
                              help_text="Aparece como um card clicável acima do texto. Aceita JPG, PNG e GIF animado.")
    position = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)
    clicks = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.label


class LinkClick(models.Model):
    item = models.ForeignKey(LinkItem, on_delete=models.CASCADE, related_name="click_log")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    referrer = models.CharField(max_length=60, blank=True)


class LinkAd(TimeStampedModel):
    PLACE_TOP = "TOPO"
    PLACE_BETWEEN = "ENTRE"
    PLACE_FOOTER = "RODAPE"
    PLACE_CHOICES = [(PLACE_TOP, "Topo da página"), (PLACE_BETWEEN, "Entre os links"), (PLACE_FOOTER, "Rodapé")]

    name = models.CharField("nome interno", max_length=80)
    title = models.CharField("título", max_length=60)
    text = models.CharField("texto", max_length=140, blank=True)
    image = models.ImageField("imagem ou GIF", upload_to=ad_upload_to, blank=True,
                              help_text="Opcional. JPG, PNG ou GIF animado. Recomendado 1200×628 (banner) ou 1080×1080.")
    url = models.CharField("link de destino", max_length=500, validators=[validate_web_url])
    cta = models.CharField("texto do botão", max_length=30, default="Saiba mais")
    placement = models.CharField("posição", max_length=8, choices=PLACE_CHOICES, default=PLACE_BETWEEN)
    weight = models.PositiveSmallIntegerField("peso", default=1, help_text="Peso maior aparece mais vezes.")
    active = models.BooleanField("ativo", default=True)
    starts_at = models.DateTimeField("início", null=True, blank=True)
    ends_at = models.DateTimeField("fim", null=True, blank=True)
    impressions = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-active", "name"]
        verbose_name = "anúncio"

    def __str__(self):
        return self.name

    @property
    def ctr(self):
        return round(self.clicks * 100 / self.impressions, 2) if self.impressions else 0


class LinksSettings(models.Model):
    """Configuração única do módulo, editada pelo master."""

    signup_open = models.BooleanField("cadastro aberto ao público", default=True)
    premium_price = models.DecimalField("preço do Premium (R$/mês)", max_digits=8, decimal_places=2,
                                        default=Decimal("49.90"))
    ads_enabled = models.BooleanField("exibir anúncios no plano Grátis", default=True)
    ad_every = models.PositiveSmallIntegerField("anúncio a cada N links", default=3)
    show_badge = models.BooleanField("selo 'Crie seu link grátis' no plano Grátis", default=True)
    mp_access_token = EncryptedTextField("Access Token do Mercado Pago", blank=True, default="",
                                         help_text="Credenciais de produção (APP_USR-...). Fica criptografado.")
    mp_webhook_secret = EncryptedTextField("Assinatura secreta do webhook", blank=True, default="",
                                           help_text="Em Suas integrações → Webhooks → Assinatura secreta.")
    grace_days = models.PositiveSmallIntegerField("dias de tolerância após falha de pagamento", default=3)

    class Meta:
        verbose_name = "configuração do Link na bio público"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def price_display(self):
        return f"{self.premium_price:.2f}".replace(".", ",")

    @property
    def mercadopago_ready(self):
        return bool(self.mp_access_token)


class LinkSubscription(TimeStampedModel):
    STATUS_CHOICES = [("pending", "Aguardando pagamento"), ("authorized", "Ativa"), ("paused", "Pausada"),
                      ("cancelled", "Cancelada")]

    profile = models.ForeignKey(LinkProfile, on_delete=models.CASCADE, related_name="subscriptions")
    preapproval_id = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="pending")
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    init_point = models.URLField(max_length=500, blank=True)
    payer_email = models.EmailField(blank=True)
    next_payment_date = models.DateTimeField(null=True, blank=True)
    last_payment_at = models.DateTimeField(null=True, blank=True)
    raw = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "assinatura Premium"

    def __str__(self):
        return f"{self.profile} · {self.get_status_display()}"


class LinkPayment(models.Model):
    """Cobranças mensais (authorized_payments) recebidas pelo webhook."""

    subscription = models.ForeignKey(LinkSubscription, on_delete=models.CASCADE, related_name="payments")
    payment_id = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=30)
    amount = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    paid_at = models.DateTimeField(null=True, blank=True)
    raw = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
