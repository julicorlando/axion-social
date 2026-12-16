from datetime import timedelta

from django.contrib.auth import logout
from django.shortcuts import redirect
from django.utils import timezone

from apps.core.utils import client_ip, user_agent

from .models import UserSession


class SessionTrackingMiddleware:
    """Registra sessões ativas e encerra sessões revogadas remotamente."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and request.session.session_key:
            key = request.session.session_key
            tracked = UserSession.objects.filter(session_key=key).first()
            if tracked is None:
                if request.session.get("_tracked"):
                    # sessão foi encerrada remotamente
                    logout(request)
                    return redirect("accounts:login")
                UserSession.objects.create(user=user, session_key=key, ip_address=client_ip(request),
                                           user_agent=user_agent(request))
                request.session["_tracked"] = True
            elif tracked.last_seen < timezone.now() - timedelta(minutes=5):
                UserSession.objects.filter(pk=tracked.pk).update(last_seen=timezone.now())
        return self.get_response(request)
