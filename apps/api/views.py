from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.campaigns.models import Campaign
from apps.media_library.models import MediaAsset
from apps.publications import services
from apps.publications.models import Publication, PublicationStatus
from apps.social_accounts.models import SocialAccount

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


class MediaAssetViewSet(CompanyScopedMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = MediaAssetSerializer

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
