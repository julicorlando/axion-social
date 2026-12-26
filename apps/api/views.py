from pathlib import Path

from django.db import transaction
from drf_spectacular.utils import extend_schema
from PIL import Image
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from apps.campaigns.models import Campaign
from apps.media_library.models import MediaAsset
from apps.media_library.services import UploadError, create_asset
from apps.publications import services
from apps.publications.models import Publication, PublicationStatus
from apps.social_accounts.models import SocialAccount

from .authentication import ApiKeyAuthentication
from .permissions import HasCompanyContext
from .serializers import (
    CampaignSerializer,
    MediaAssetSerializer,
    PublicationSerializer,
    ScheduleSerializer,
    SocialAccountSerializer,
)


class CompanyScopedMixin:
    queryset = None  # definido em get_queryset (sempre filtrado por empresa)
    @property
    def company(self):
        return getattr(self.request._request, "company", None)

    def scoped(self, model):
        if getattr(self, "swagger_fake_view", False) or self.company is None:
            return model.objects.none()
        return model.objects.filter(company=self.company)

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["company"] = self.company
        return ctx


class SocialAccountViewSet(CompanyScopedMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = SocialAccountSerializer

    def get_queryset(self):
        return self.scoped(SocialAccount)


class CampaignViewSet(CompanyScopedMixin, viewsets.ModelViewSet):
    serializer_class = CampaignSerializer

    def get_queryset(self):
        return self.scoped(Campaign)

    def perform_create(self, serializer):
        serializer.save(company=self.company, created_by=self.request.user)


class MediaUploadSerializer(serializers.Serializer):
    file = serializers.FileField(write_only=True)
    title = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")

    def validate_file(self, value):
        ext = Path(value.name).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".mp4"):
            raise serializers.ValidationError("Envie uma imagem JPEG, PNG ou um vídeo MP4.")
        if ext == ".mp4":
            header = value.read(12)
            value.seek(0)
            if header[4:8] != b"ftyp":
                raise serializers.ValidationError("Cabeçalho MP4 inválido.")
        else:
            try:
                with Image.open(value) as image:
                    if image.format != ("PNG" if ext == ".png" else "JPEG"):
                        raise serializers.ValidationError("A extensão não corresponde à imagem.")
            except (OSError, Image.DecompressionBombError, ValueError) as exc:
                raise serializers.ValidationError("Imagem inválida.") from exc
            finally:
                value.seek(0)
        return value


class MediaAssetViewSet(CompanyScopedMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = MediaAssetSerializer

    @extend_schema(
        request={"multipart/form-data": MediaUploadSerializer},
        responses={201: MediaAssetSerializer},
        description="Envie um arquivo JPEG, PNG ou MP4 com uma chave de escrita. Use o id retornado em media_ids.",
    )
    @action(detail=False, methods=["post"], parser_classes=[MultiPartParser],
            authentication_classes=[ApiKeyAuthentication], permission_classes=[HasCompanyContext])
    def upload(self, request):
        data = MediaUploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            asset = create_asset(self.company, data.validated_data["file"], request.user,
                                 title=data.validated_data["title"])
        except UploadError as exc:
            raise serializers.ValidationError({"file": [str(exc)]}) from exc
        return Response(self.get_serializer(asset).data, status=status.HTTP_201_CREATED)

    def get_queryset(self):
        return self.scoped(MediaAsset).filter(deleted_at__isnull=True)


class PublicationViewSet(CompanyScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                         mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = PublicationSerializer
    lookup_field = "uuid"

    def required_scope(self, request):
        return "publish" if getattr(self, "action", None) in ("schedule", "cancel") else None

    def get_queryset(self):
        qs = self.scoped(Publication).prefetch_related("media_items__asset")
        if s := self.request.query_params.get("status"):
            qs = qs.filter(status=s)
        return qs

    @transaction.atomic
    def perform_create(self, serializer):
        media_ids = serializer.validated_data.pop("media_ids", [])
        pub = serializer.save(company=self.company, created_by=self.request.user,
                              timezone=serializer.validated_data.get("timezone") or self.company.timezone)
        services.set_media(pub, media_ids)
        services.record(pub, "criada_api", self.request.user)

    @transaction.atomic
    def perform_update(self, serializer):
        if not serializer.instance.is_editable:
            from rest_framework.exceptions import ValidationError

            raise ValidationError("Publicação não pode mais ser editada.")
        media_ids = serializer.validated_data.pop("media_ids", None)
        pub = serializer.save()
        if media_ids is not None:
            services.set_media(pub, media_ids)
        services.record(pub, "editada_api", self.request.user)

    @extend_schema(request=ScheduleSerializer, responses=PublicationSerializer)
    @action(detail=True, methods=["post"])
    def schedule(self, request, uuid=None):
        pub = self.get_object()
        ser = ScheduleSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            services.schedule(pub, request.user, ser.validated_data["scheduled_at"])
        except services.PublicationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(PublicationSerializer(pub, context=self.get_serializer_context()).data)

    @extend_schema(request=None, responses=PublicationSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, uuid=None):
        pub = self.get_object()
        try:
            services.cancel(pub, request.user)
        except services.PublicationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(PublicationSerializer(pub, context=self.get_serializer_context()).data)

    @extend_schema(request=None, responses=PublicationSerializer)
    @action(detail=True, methods=["post"], url_path="submit-approval")
    def submit_approval(self, request, uuid=None):
        pub = self.get_object()
        try:
            services.submit_for_approval(pub, request.user)
        except services.PublicationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(PublicationSerializer(pub, context=self.get_serializer_context()).data)


__all__ = ["PublicationStatus"]
