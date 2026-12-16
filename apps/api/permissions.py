from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.companies.roles import user_can

from .models import ApiKey


class HasCompanyContext(BasePermission):
    message = "Sem empresa selecionada ou sem permissão."

    def has_permission(self, request, view):
        company = getattr(request._request, "company", None)
        if company is None or not company.is_operational:
            return False
        key = request.auth if isinstance(request.auth, ApiKey) else None
        required = getattr(view, "required_scope", None)
        if callable(required):
            required = required(request)
        required = required or ("read" if request.method in SAFE_METHODS else "write")
        if key is not None:
            return required in key.scopes
        cap = "publication.view" if request.method in SAFE_METHODS else "publication.create"
        if required == "publish":
            cap = "publication.schedule"
        return user_can(request._request, cap)
