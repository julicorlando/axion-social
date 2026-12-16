from django.utils import timezone
from rest_framework import authentication, exceptions

from apps.core.utils import sha256

from .models import ApiKey


def resolve_api_key(raw):
    if not raw or not raw.startswith("axs_"):
        return None
    key = ApiKey.objects.select_related("company", "created_by").filter(key_hash=sha256(raw)).first()
    if key is None or not key.is_active:
        return None
    if not key.company.is_operational:
        return None
    if key.last_used_at is None or (timezone.now() - key.last_used_at).total_seconds() > 300:
        ApiKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
    return key


class ApiKeyAuthentication(authentication.BaseAuthentication):
    keyword = "Bearer"

    def authenticate(self, request):
        header = authentication.get_authorization_header(request).decode()
        if not header.startswith(self.keyword + " "):
            return None
        key = resolve_api_key(header[len(self.keyword) + 1:].strip())
        if key is None or key.created_by is None or not key.created_by.is_active:
            raise exceptions.AuthenticationFailed("Chave de API inválida, revogada ou expirada.")
        request._request.company = key.company
        request._request.membership = None
        request._request.api_key = key
        return key.created_by, key

    def authenticate_header(self, request):
        return self.keyword


try:
    from drf_spectacular.extensions import OpenApiAuthenticationExtension

    class ApiKeyAuthScheme(OpenApiAuthenticationExtension):
        target_class = "apps.api.authentication.ApiKeyAuthentication"
        name = "ChaveDeAPI"

        def get_security_definition(self, auto_schema):
            return {"type": "http", "scheme": "bearer", "description": "Chave de API da empresa (axs_...)"}
except ImportError:  # pragma: no cover
    pass
