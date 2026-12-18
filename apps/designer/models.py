from django.db import models

from apps.core.models import TimeStampedModel

FORMATS = {
    "feed_quadrado": ("Feed quadrado", 1080, 1080),
    "feed_vertical": ("Feed vertical", 1080, 1350),
    "stories": ("Stories", 1080, 1920),
    "capa_reels": ("Capa de Reels", 1080, 1920),
}


class DesignProject(TimeStampedModel):
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="design_projects")
    name = models.CharField("nome", max_length=150)
    format = models.CharField("formato", max_length=20, choices=[(k, v[0]) for k, v in FORMATS.items()],
                              default="feed_quadrado")
    width = models.PositiveIntegerField(default=1080)
    height = models.PositiveIntegerField(default=1080)
    canvas_json = models.JSONField("conteúdo do editor", default=dict, blank=True)
    is_template = models.BooleanField("template editável", default=False)
    preview = models.ForeignKey("media_library.MediaAsset", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    thumbnail = models.TextField("miniatura", blank=True, help_text="Prévia da 1ª página (data URL JPEG pequena).")

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "projeto de arte"
