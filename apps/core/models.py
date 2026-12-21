from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField("criado em", auto_now_add=True)
    updated_at = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        abstract = True


class SalesLead(TimeStampedModel):
    name = models.CharField(max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=24, blank=True)
    instagram = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=12, default="novo")
    device = models.CharField(max_length=60, blank=True)
    visit = models.CharField(max_length=32, blank=True)


class ProfileConsultation(TimeStampedModel):
    """Consulta gratuita de perfil feita na página inicial (avaliação pública)."""

    username = models.CharField("perfil consultado", max_length=30, db_index=True)
    ok = models.BooleanField("avaliado", default=False)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    followers = models.PositiveIntegerField(null=True, blank=True)
    posts_30d = models.PositiveIntegerField(null=True, blank=True)
    engagement_rate = models.FloatField(null=True, blank=True)
    device = models.CharField(max_length=60, blank=True)
    browser_id = models.CharField("navegador (hash)", max_length=12, blank=True, db_index=True)
    network_id = models.CharField("rede (hash)", max_length=12, blank=True)
    status = models.CharField(max_length=12, default="novo")
    lead = models.ForeignKey(SalesLead, null=True, blank=True, on_delete=models.SET_NULL, related_name="consultations")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "consulta de perfil"
