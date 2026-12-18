from django.db import models
from django.utils import timezone

from apps.core.crypto import EncryptedTextField
from apps.core.models import TimeStampedModel

PROVIDERS = [
    ("openai", "OpenAI"),
    ("anthropic", "Anthropic Claude"),
    ("gemini", "Google Gemini"),
    ("ollama", "Ollama (local)"),
]


class AIProviderConfig(TimeStampedModel):
    """Configuração de provedor de IA. company nulo = configuração global (MASTER)."""

    company = models.ForeignKey("companies.Company", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="ai_providers")
    provider = models.CharField("provedor", max_length=20, choices=PROVIDERS)
    api_key = EncryptedTextField("chave de API", blank=True, default="")
    base_url = models.URLField("URL base", blank=True, help_text="Obrigatório para Ollama. Ex.: http://ollama:11434")
    model = models.CharField("modelo", max_length=100)
    is_active = models.BooleanField("ativo", default=True)
    is_default = models.BooleanField("padrão", default=False)

    class Meta:
        ordering = ["-is_default", "provider"]
        verbose_name = "provedor de IA"


class AIUsage(models.Model):
    counts_for_quota = models.BooleanField(default=True)
    company = models.ForeignKey("companies.Company", null=True, on_delete=models.CASCADE, related_name="ai_usage")
    user = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    provider = models.CharField(max_length=20)
    model = models.CharField(max_length=100)
    feature = models.CharField(max_length=40)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    success = models.BooleanField(default=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class AIGeneration(models.Model):
    """Histórico de gerações (isolado por empresa)."""

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="ai_generations")
    user = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    feature = models.CharField(max_length=40)
    prompt = models.TextField()
    output = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class CreditLimit(models.Model):
    membership = models.OneToOneField("companies.Membership", on_delete=models.CASCADE, related_name="credit_limit")
    monthly = models.PositiveIntegerField()
