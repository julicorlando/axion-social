from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class InstagramComment(models.Model):
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="ig_comments")
    social_account = models.ForeignKey("social_accounts.SocialAccount", on_delete=models.CASCADE,
                                       related_name="comments")
    comment_id = models.CharField(max_length=64)
    media_id = models.CharField(max_length=64, blank=True)
    parent_id = models.CharField(max_length=64, blank=True)
    username = models.CharField(max_length=100, blank=True)
    text = models.TextField(blank=True)
    commented_at = models.DateTimeField(null=True, blank=True)
    is_hidden = models.BooleanField(default=False)
    is_own = models.BooleanField(default=False)
    replied = models.BooleanField(default=False)
    received_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("social_account", "comment_id")]
        ordering = ["-commented_at", "-received_at"]


class QuickReply(TimeStampedModel):
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="quick_replies")
    title = models.CharField("atalho", max_length=80)
    text = models.TextField("resposta")

    class Meta:
        ordering = ["title"]
