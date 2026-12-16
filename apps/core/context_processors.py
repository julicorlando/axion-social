from django.conf import settings

from apps.core.navigation import build_menu


def platform(request):
    ctx = {
        "PLATFORM_NAME": "Axion Social",
        "PLATFORM_SLOGAN": "Sua marca. Seu conteúdo. No momento certo.",
        "SITE_URL": settings.SITE_URL,
    }
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        ctx["menu"] = build_menu(request)
        ctx["current_company"] = getattr(request, "company", None)
        ctx["current_membership"] = getattr(request, "membership", None)
        ctx["user_companies"] = getattr(request, "user_companies", [])
        from apps.notifications.models import Notification

        company = getattr(request, "company", None)
        qs = Notification.objects.filter(user=user, read_at__isnull=True)
        if company:
            qs = qs.filter(company=company)
        ctx["unread_notifications"] = qs.count()
    return ctx
