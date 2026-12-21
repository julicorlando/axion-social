from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpResponseRedirect

# Fluxos que a Meta e o Mercado Pago só aceitam no domínio cadastrado (SITE_URL).
CANONICAL_PREFIXES = ("/integracoes/", "/trafego/conectar/")


class CanonicalOAuthMiddleware:
    """Nos domínios extras, leva as conexões com a Meta para o domínio canônico (URL de retorno cadastrada)."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.canonical = urlsplit(settings.SITE_URL).hostname or ""

    def __call__(self, request):
        host = request.get_host().split(":")[0].lower()
        if (self.canonical and host != self.canonical and host in settings.EXTRA_DOMAINS
                and request.method == "GET" and request.path.startswith(CANONICAL_PREFIXES)):
            return HttpResponseRedirect(settings.SITE_URL + request.get_full_path())
        return self.get_response(request)
