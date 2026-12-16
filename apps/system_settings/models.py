from django.db import models

from apps.core.models import TimeStampedModel


class LegalPage(TimeStampedModel):
    SLUGS = [("privacidade", "Política de privacidade"), ("termos", "Termos de uso"),
             ("exclusao-de-dados", "Instruções de exclusão de dados")]
    slug = models.SlugField(unique=True, choices=SLUGS)
    title = models.CharField("título", max_length=150)
    content = models.TextField("conteúdo (Markdown simples)")
    is_draft = models.BooleanField("rascunho (pendente de revisão jurídica)", default=True)
    updated_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        verbose_name = "página jurídica"

    def __str__(self):
        return self.title


class GlobalSetting(TimeStampedModel):
    key = models.CharField(max_length=80, unique=True)
    value = models.JSONField(default=dict, blank=True)
    description = models.CharField(max_length=255, blank=True)
