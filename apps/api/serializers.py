from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.campaigns.models import Campaign
from apps.media_library.models import MediaAsset
from apps.publications.models import Publication
from apps.social_accounts.models import SocialAccount


class SocialAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = SocialAccount
        fields = ["id", "network", "provider", "external_id", "username", "name", "account_type", "followers_count",
                  "media_count", "status", "token_expires_at", "last_sync_at"]


class CampaignSerializer(serializers.ModelSerializer):
    class Meta:
        model = Campaign
        fields = ["id", "name", "objective", "target_audience", "start_date", "end_date", "status", "color", "hashtags"]


class MediaAssetSerializer(serializers.ModelSerializer):
    class Meta:
        model = MediaAsset
        fields = ["id", "uuid", "original_name", "title", "kind", "category", "width", "height", "duration_seconds",
                  "size_bytes", "alt_text", "created_at"]


class PublicationSerializer(serializers.ModelSerializer):
    media_ids = serializers.ListField(child=serializers.IntegerField(), write_only=True, required=False, max_length=10)
    media = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Publication
        fields = ["id", "uuid", "title", "caption", "hashtags", "first_comment", "alt_text", "post_type", "social_account",
                  "campaign", "scheduled_at", "timezone", "status", "status_display", "external_id", "permalink",
                  "published_at", "last_error", "is_ai_generated", "collaborators", "user_tags", "trial_strategy",
                  "thumb_offset_ms", "audio_name", "comments_enabled", "media", "media_ids", "created_at", "updated_at"]
        read_only_fields = ["uuid", "status", "external_id", "permalink", "published_at", "last_error", "scheduled_at"]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_media(self, obj):
        return [{"id": a.pk, "kind": a.kind, "name": str(a)} for a in obj.ordered_media()]

    def validate_collaborators(self, value):
        users = [str(u).strip().lstrip("@").lower() for u in (value or []) if str(u).strip()]
        if len(users) > 3:
            raise serializers.ValidationError("No máximo 3 colaboradores.")
        return users

    def validate_user_tags(self, value):
        out = []
        for t in value or []:
            if isinstance(t, str):
                t = {"username": t}
            if not isinstance(t, dict) or not t.get("username"):
                raise serializers.ValidationError("Use uma lista de @ ou de objetos {username, x, y}.")
            item = {"username": str(t["username"]).strip().lstrip("@").lower()}
            for k in ("x", "y"):
                if t.get(k) is not None:
                    item[k] = float(t[k])
            out.append(item)
        return out[:20]

    def validate_social_account(self, value):
        if value and value.company_id != self.context["company"].id:
            raise serializers.ValidationError("Conta social inválida.")
        return value

    def validate_campaign(self, value):
        if value and value.company_id != self.context["company"].id:
            raise serializers.ValidationError("Campanha inválida.")
        return value


class ScheduleSerializer(serializers.Serializer):
    scheduled_at = serializers.DateTimeField(help_text="ISO 8601 com fuso. Ex.: 2027-01-10T09:30:00-03:00")
