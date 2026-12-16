from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.core.utils import raw_client_ip, sha256

from .models import LoginAttempt


def _ip_hash(request):
    return sha256(raw_client_ip(request) + settings.SECRET_KEY[:16])


def is_locked(request, email: str) -> bool:
    since = timezone.now() - timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
    email = email.lower()
    by_email = LoginAttempt.objects.filter(email=email, success=False, created_at__gte=since).count()
    by_ip = LoginAttempt.objects.filter(ip_hash=_ip_hash(request), success=False, created_at__gte=since).count()
    return by_email >= settings.LOGIN_MAX_ATTEMPTS or by_ip >= settings.LOGIN_MAX_ATTEMPTS * 4


def register_attempt(request, email: str, success: bool):
    LoginAttempt.objects.create(email=email.lower(), ip_hash=_ip_hash(request), success=success)
    if success:
        since = timezone.now() - timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
        LoginAttempt.objects.filter(email=email.lower(), success=False, created_at__gte=since).delete()
