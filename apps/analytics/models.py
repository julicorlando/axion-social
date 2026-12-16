from django.db import models
from django.utils import timezone


class AccountInsightSnapshot(models.Model):
    """Métricas diárias da conta. Campos nulos = métrica indisponível na API."""

    social_account = models.ForeignKey("social_accounts.SocialAccount", on_delete=models.CASCADE,
                                       related_name="insight_snapshots")
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="+")
    date = models.DateField(db_index=True)
    followers_count = models.PositiveIntegerField(null=True, blank=True)
    follows_count = models.PositiveIntegerField(null=True, blank=True)
    media_count = models.PositiveIntegerField(null=True, blank=True)
    reach = models.PositiveIntegerField(null=True, blank=True)
    views = models.PositiveIntegerField(null=True, blank=True)
    profile_views = models.PositiveIntegerField(null=True, blank=True)
    accounts_engaged = models.PositiveIntegerField(null=True, blank=True)
    total_interactions = models.PositiveIntegerField(null=True, blank=True)
    likes = models.PositiveIntegerField(null=True, blank=True)
    comments = models.PositiveIntegerField(null=True, blank=True)
    shares = models.PositiveIntegerField(null=True, blank=True)
    saves = models.PositiveIntegerField(null=True, blank=True)
    unavailable_metrics = models.JSONField(default=list, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("social_account", "date")]
        ordering = ["date"]


class MediaInsight(models.Model):
    """Métricas por publicação (mídia do Instagram)."""

    social_account = models.ForeignKey("social_accounts.SocialAccount", on_delete=models.CASCADE,
                                       related_name="media_insights")
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="+")
    publication = models.ForeignKey("publications.Publication", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="insights")
    media_id = models.CharField(max_length=64)
    media_type = models.CharField(max_length=30, blank=True)
    media_product_type = models.CharField(max_length=30, blank=True)
    caption = models.TextField(blank=True)
    permalink = models.URLField(max_length=500, blank=True)
    thumbnail_url = models.URLField(max_length=1000, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    reach = models.PositiveIntegerField(null=True, blank=True)
    views = models.PositiveIntegerField(null=True, blank=True)
    likes = models.PositiveIntegerField(null=True, blank=True)
    comments = models.PositiveIntegerField(null=True, blank=True)
    shares = models.PositiveIntegerField(null=True, blank=True)
    saves = models.PositiveIntegerField(null=True, blank=True)
    total_interactions = models.PositiveIntegerField(null=True, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("social_account", "media_id")]
        ordering = ["-posted_at"]

    @property
    def engagement(self):
        if self.total_interactions is not None:
            return self.total_interactions
        vals = [self.likes, self.comments, self.shares, self.saves]
        if all(v is None for v in vals):
            return None
        return sum(v or 0 for v in vals)
