"""Cliente HTTP para as APIs oficiais da Meta (Instagram Graph API).

Hosts:
- https://graph.instagram.com  → Instagram API com Instagram Login
- https://graph.facebook.com   → Instagram API com Facebook Login
A versão é configurável em META_GRAPH_API_VERSION.
"""

import logging

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

TRANSIENT_CODES = {1, 2, 4, 17, 32, 341, 613, 80001, 80002}
RATE_LIMIT_CODES = {4, 17, 32, 613, 80001, 80002}
AUTH_CODES = {190, 102, 463, 467}
PERMISSION_CODES = {10} | set(range(200, 300))


class MetaAPIError(Exception):
    def __init__(self, message, *, status=None, code=None, subcode=None, is_transient=False, payload=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.subcode = subcode
        self.payload = payload or {}
        self.is_transient = is_transient or (status is not None and status >= 500)
        self.is_auth_error = code in AUTH_CODES
        self.is_permission_error = code in PERMISSION_CODES
        self.is_rate_limit = code in RATE_LIMIT_CODES

    def __str__(self):
        base = super().__str__()
        extra = f" (código {self.code}" + (f"/{self.subcode}" if self.subcode else "") + ")" if self.code else ""
        return base + extra


class MetaTimeoutError(Exception):
    """Timeout/erro de rede: o resultado da operação é desconhecido."""


def _raise_for(resp: httpx.Response):
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.status_code < 400 and "error" not in data:
        return data
    err = data.get("error", {}) if isinstance(data, dict) else {}
    if isinstance(err, str):  # formato do endpoint de OAuth do Instagram
        err = {"message": data.get("error_message") or err, "code": data.get("code")}
    code = err.get("code")
    raise MetaAPIError(
        err.get("error_user_msg") or err.get("message") or f"Erro HTTP {resp.status_code}",
        status=resp.status_code,
        code=code,
        subcode=err.get("error_subcode"),
        is_transient=bool(err.get("is_transient")) or code in TRANSIENT_CODES,
        payload=data,
    )


def request(method, url, *, params=None, data=None, headers=None, timeout=None):
    timeout = timeout or settings.META_HTTP_TIMEOUT
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.request(method, url, params=params, data=data, headers=headers)
    except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
        raise MetaTimeoutError(f"Falha de comunicação com a Meta: {exc.__class__.__name__}") from exc
    return _raise_for(resp)


class GraphClient:
    def __init__(self, access_token: str, host: str = "https://graph.instagram.com", version: str | None = None):
        self.token = access_token
        self.host = host.rstrip("/")
        self.version = version or settings.META_GRAPH_API_VERSION

    @classmethod
    def for_account(cls, account):
        return cls(account.access_token, account.graph_host)

    def url(self, path):
        return f"{self.host}/{self.version}/{path.lstrip('/')}"

    def get(self, path, **params):
        params["access_token"] = self.token
        return request("GET", self.url(path), params=params)

    def post(self, path, **data):
        data["access_token"] = self.token
        return request("POST", self.url(path), data=data)

    def delete(self, path, **params):
        params["access_token"] = self.token
        return request("DELETE", self.url(path), params=params)
