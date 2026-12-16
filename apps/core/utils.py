import hashlib
import ipaddress
import secrets

from django.conf import settings


def client_ip(request) -> str | None:
    """IP do cliente conforme a política de privacidade (IP_LOGGING_MODE)."""
    mode = settings.IP_LOGGING_MODE
    if mode == "off" or request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR", "")
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if mode == "anonymized":
        prefix = 24 if addr.version == 4 else 48
        net = ipaddress.ip_network(f"{addr}/{prefix}", strict=False)
        return str(net.network_address)
    return str(addr)


def raw_client_ip(request) -> str:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR", "")


def user_agent(request) -> str:
    return (request.META.get("HTTP_USER_AGENT", "") or "")[:300]


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def random_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def absolute_url(path: str) -> str:
    return f"{settings.SITE_URL}{path}"
