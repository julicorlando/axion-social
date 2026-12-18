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
