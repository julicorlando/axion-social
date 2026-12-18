import logging

from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from apps.system_settings.models import LegalPage

logger = logging.getLogger(__name__)


def landing(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    from apps.links.models import LinksSettings

    return render(request, "public/landing.html", {"links_price": LinksSettings.get().price_display})


def legal_page(request, slug):
    page = LegalPage.objects.filter(slug=slug).first()
    return render(request, "public/legal.html", {"page": page, "slug": slug})


@never_cache
def health(request):
    checks = {}
    ok = True
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["database"] = f"erro: {exc.__class__.__name__}"
        ok = False
    try:
        cache.set("health", "1", 5)
        checks["cache"] = "ok" if cache.get("health") == "1" else "erro"
    except Exception as exc:  # noqa: BLE001
        checks["cache"] = f"erro: {exc.__class__.__name__}"
        ok = False
    return JsonResponse({"status": "ok" if ok else "degradado", "checks": checks}, status=200 if ok else 503)


def error_403(request, exception=None):
    return render(request, "errors/403.html", {"message": str(exception or "")}, status=403)


def error_404(request, exception=None):
    return render(request, "errors/404.html", status=404)


def error_500(request):
    return render(request, "errors/500.html", status=500)
