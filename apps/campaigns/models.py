from django.db import models

from apps.core.models import TimeStampedModel


class Campaign(TimeStampedModel):
    STATUS = [("PLANEJADA", "Planejada"), ("ATIVA", "Ativa"), ("PAUSADA", "Pausada"),
              ("CONCLUIDA", "Concluída")]
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="campaigns")
    name = models.CharField("nome", max_length=150)
    objective = models.TextField("objetivo", blank=True)
    target_audience = models.TextField("público-alvo", blank=True)
    start_date = models.DateField("início", null=True, blank=True)
    end_date = models.DateField("término", null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="PLANEJADA")
    color = models.CharField("cor", max_length=7, default="#7C3AED")
    hashtags = models.TextField("hashtags da campanha", blank=True)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-start_date", "name"]
        verbose_name = "campanha"

    def __str__(self):
        return self.name


class ContentIdea(TimeStampedModel):
    """Banco de ideias."""

    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="ideas")
    campaign = models.ForeignKey(Campaign, null=True, blank=True, on_delete=models.SET_NULL, related_name="ideas")
    title = models.CharField("ideia", max_length=200)
    description = models.TextField("detalhes", blank=True)
    format_hint = models.CharField("formato sugerido", max_length=30, blank=True)
    used = models.BooleanField("já utilizada", default=False)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["used", "-created_at"]
