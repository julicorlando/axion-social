"""Endpoint de entrada para o ApPlanner (autenticado pela chave de API da empresa, escopo de escrita)."""
from django.urls import path
from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.api.permissions import HasCompanyContext

from . import applanner


class EventSerializer(serializers.Serializer):
    tipo = serializers.ChoiceField(choices=applanner.KINDS)
    dados = serializers.DictField()


class ApplannerEventView(APIView):
    permission_classes = [HasCompanyContext]
    required_scope = "write"

    @extend_schema(
        tags=["Integrações"], request=EventSerializer, summary="Evento do ApPlanner → publicação com arte",
        description="Cria automaticamente um story/post com arte e envia para aprovação.",
        examples=[OpenApiExample("Horários livres", value={"tipo": "horarios_livres", "dados": {
            "data": "2026-12-16", "horarios": ["14:00", "15:30"], "servico": "Corte"}})])
    def post(self, request):
        ser = EventSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            ev = applanner.handle_event(request._request.company, request.user, ser.validated_data["tipo"],
                                        ser.validated_data["dados"])
        except applanner.IntegrationError as exc:
            return Response({"erro": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        pub = ev.publication
        return Response({"evento": ev.pk, "publicacao": str(pub.uuid), "status": pub.status,
                         "titulo": pub.title}, status=status.HTTP_201_CREATED)


app_name = "growth-api"
urlpatterns = [path("applanner/eventos/", ApplannerEventView.as_view(), name="applanner_event")]
