import logging

from apps.core.utils import client_ip

from .models import AuditLog

logger = logging.getLogger(__name__)

SENSITIVE_KEYS = {"password", "token", "access_token", "secret", "api_key", "code"}


def _clean(data):
    if not isinstance(data, dict):
        return {}
    return {k: ("***" if k.lower() in SENSITIVE_KEYS else v) for k, v in data.items()}


def log_action(action, *, request=None, user=None, company=None, obj=None, description="", data=None):
    try:
        if request is not None:
            user = user or (request.user if request.user.is_authenticated else None)
            company = company or getattr(request, "company", None)
        AuditLog.objects.create(
            company=company,
            user=user,
            action=action,
            object_type=obj.__class__.__name__ if obj is not None else "",
            object_id=str(getattr(obj, "pk", "") or "") if obj is not None else "",
            description=description[:255],
            data=_clean(data or {}),
            ip_address=client_ip(request) if request is not None else None,
        )
    except Exception:  # auditoria nunca deve derrubar a operação principal
        logger.exception("Falha ao registrar auditoria: %s", action)
