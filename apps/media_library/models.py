import os
import uuid

from django.db import models
from django.db.models import Sum
from django.utils import timezone

from apps.core.models import TimeStampedModel


def asset_upload_to(instance, filename):
    ext = os.path.splitext(filename)[1].lower()[:10]
    now = timezone.now()
    return f"empresas/{instance.company.uuid}/biblioteca/{now:%Y/%m}/{uuid.uuid4().hex}{ext}"


def derivative_upload_to(instance, filename):
    now = timezone.now()
    return f"empresas/{instance.company.uuid}/derivados/{now:%Y/%m}/{uuid.uuid4().hex}_{filename}"


class MediaFolder(TimeStampedModel):
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="media_folders")
    name = models.CharField("nome", max_length=100)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")

    class Meta:
        ordering = ["name"]
        unique_together = [("company", "parent", "name")]
        verbose_name = "pasta"

    def __str__(self):
        return self.name


class MediaTag(models.Model):
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="media_tags")
    name = models.CharField(max_length=50)

    class Meta:
        unique_together = [("company", "name")]
        ordering = ["name"]

    def __str__(self):
        return self.name


class MediaAssetQuerySet(models.QuerySet):
    def for_company(self, company):
        return self.filter(company=company)

    def alive(self):
        return self.filter(deleted_at__isnull=True)

    def trashed(self):
        return self.filter(deleted_at__isnull=False)


class MediaAsset(TimeStampedModel):
    KIND_IMAGE = "IMAGEM"
    KIND_VIDEO = "VIDEO"
    KIND_DOCUMENT = "DOCUMENTO"
    KIND_FONT = "FONTE"
    KIND_CHOICES = [(KIND_IMAGE, "Imagem"), (KIND_VIDEO, "Vídeo"), (KIND_DOCUMENT, "Documento"),
                    (KIND_FONT, "Fonte")]
    CATEGORY_CHOICES = [
        ("geral", "Geral"), ("logotipo", "Logotipo"), ("arte", "Arte"), ("template", "Template"),
        ("fotografia", "Fotografia"), ("manual", "Manual de identidade"),
    ]

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="media_assets")
    folder = models.ForeignKey(MediaFolder, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="assets")
    tags = models.ManyToManyField(MediaTag, blank=True, related_name="assets")
    file = models.FileField("arquivo", upload_to=asset_upload_to, max_length=300)
    publish_file = models.FileField("versão para publicação", upload_to=derivative_upload_to, blank=True,
                                    max_length=300)
    thumbnail = models.FileField(upload_to=derivative_upload_to, blank=True, max_length=300)
    original_name = models.CharField("nome original", max_length=255)
    title = models.CharField("título", max_length=150, blank=True)
    kind = models.CharField("tipo", max_length=10, choices=KIND_CHOICES)
    category = models.CharField("categoria", max_length=20, choices=CATEGORY_CHOICES, default="geral")
    mime_type = models.CharField(max_length=100, blank=True)
    size_bytes = models.BigIntegerField(default=0)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    duration_seconds = models.FloatField(null=True, blank=True)
    video_codec = models.CharField(max_length=30, blank=True)
    alt_text = models.CharField("texto alternativo", max_length=1000, blank=True)
    is_favorite = models.BooleanField("favorito", default=False)
    uploaded_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    deleted_at = models.DateTimeField(null=True, blank=True)

    objects = MediaAssetQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "mídia"
        verbose_name_plural = "mídias"

    def __str__(self):
        return self.title or self.original_name

    @property
    def is_image(self):
        return self.kind == self.KIND_IMAGE

    @property
    def is_video(self):
        return self.kind == self.KIND_VIDEO

    @property
    def aspect_ratio(self):
        if self.width and self.height:
            return self.width / self.height
        return None

    @classmethod
    def storage_used(cls, company):
        return cls.objects.filter(company=company).aggregate(total=Sum("size_bytes"))["total"] or 0
