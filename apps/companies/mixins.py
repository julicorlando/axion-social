from functools import wraps

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from .roles import user_can


def _check_company(request):
    company = request.company
    if company is None:
        return redirect("companies:none")
    if not company.is_operational and not request.user.is_master:
        return redirect("companies:suspended")
    return None


class CompanyRequiredMixin(LoginRequiredMixin):
    """Exige empresa ativa selecionada e (opcionalmente) uma capacidade."""

    capability: str | None = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        resp = _check_company(request)
        if resp:
            return resp
        if self.capability and not user_can(request, self.capability):
            raise PermissionDenied("Você não tem permissão para acessar este recurso.")
        return super().dispatch(request, *args, **kwargs)


class MasterRequiredMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not request.user.is_master:
            raise PermissionDenied("Área restrita à administração master.")
        return super().dispatch(request, *args, **kwargs)


def company_required(capability=None):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                from django.contrib.auth.views import redirect_to_login

                return redirect_to_login(request.get_full_path())
            resp = _check_company(request)
            if resp:
                return resp
            if capability and not user_can(request, capability):
                raise PermissionDenied("Você não tem permissão para esta ação.")
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def deny(request, msg="Ação não permitida."):
    messages.error(request, msg)
    raise PermissionDenied(msg)
