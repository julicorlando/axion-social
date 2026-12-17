"""Fluxos OAuth oficiais: Instagram Login (preferencial) e Facebook Login."""

import logging
from datetime import timedelta
from datetime import timezone as dt_timezone
from urllib.parse import urlencode

from django.conf import settings
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.core.utils import absolute_url, random_token, sha256
from apps.social_accounts.models import SocialAccount

from .client import GraphClient, MetaAPIError, request
from .models import OAuthState, UsedOAuthCode

logger = logging.getLogger(__name__)

IG_AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
IG_TOKEN_URL = "https://api.instagram.com/oauth/access_token"
IG_LONG_LIVED_URL = "https://graph.instagram.com/access_token"
IG_REFRESH_URL = "https://graph.instagram.com/refresh_access_token"
FB_DIALOG_URL = "https://www.facebook.com/{version}/dialog/oauth"
FB_TOKEN_URL = "https://graph.facebook.com/{version}/oauth/access_token"

PROFILE_FIELDS = "user_id,username,name,account_type,profile_picture_url,followers_count,follows_count,media_count"
REQUIRED_SCOPES_IG = {"instagram_business_basic", "instagram_business_content_publish"}
REQUIRED_SCOPES_FB = {"instagram_basic", "instagram_content_publish"}


class OAuthError(Exception):
    pass


def instagram_redirect_uri():
    return absolute_url(reverse("instagram:callback"))


def facebook_redirect_uri():
    return absolute_url(reverse("instagram:facebook_callback"))


def create_state(user, company, provider):
    OAuthState.objects.filter(expires_at__lt=timezone.now()).delete()
    st = OAuthState.objects.create(state=random_token(32), provider=provider, user=user, company=company,
                                   expires_at=timezone.now() + timedelta(minutes=10))
    return st.state


def consume_state(state, user, provider):
    """Valida e consome o state (uso único, expira em 10 min, vinculado ao usuário)."""
    if not state:
        raise OAuthError("Parâmetro state ausente.")
    with transaction.atomic():
        st = (OAuthState.objects.select_for_update().select_related("company")
              .filter(state=state, provider=provider).first())
        if st is None or st.used_at is not None or st.expires_at < timezone.now():
            raise OAuthError("Solicitação de conexão inválida ou expirada. Tente novamente.")
        if st.user_id != user.id:
            raise OAuthError("Esta solicitação de conexão pertence a outro usuário.")
        st.used_at = timezone.now()
        st.save(update_fields=["used_at"])
    return st.company


def guard_code_reuse(code):
    try:
        UsedOAuthCode.objects.create(code_hash=sha256(code))
    except IntegrityError as exc:
        raise OAuthError("Este código de autorização já foi utilizado.") from exc


# Instagram Login -------------------------------------------------------------

def instagram_authorize_url(state):
    if not settings.INSTAGRAM_APP_ID:
        raise OAuthError("INSTAGRAM_APP_ID não configurado.")
    params = {
        "client_id": settings.INSTAGRAM_APP_ID,
        "redirect_uri": instagram_redirect_uri(),
        "response_type": "code",
        "scope": ",".join(settings.INSTAGRAM_SCOPES),
        "state": state,
        "enable_fb_login": "0",
        "force_authentication": "1",
    }
    return f"{IG_AUTHORIZE_URL}?{urlencode(params)}"


def exchange_instagram_code(code):
    code = code.split("#")[0]
    guard_code_reuse(code)
    short = request("POST", IG_TOKEN_URL, data={
        "client_id": settings.INSTAGRAM_APP_ID,
        "client_secret": settings.INSTAGRAM_APP_SECRET,
        "grant_type": "authorization_code",
        "redirect_uri": instagram_redirect_uri(),
        "code": code,
    })
    if "data" in short and isinstance(short["data"], list):  # formato antigo
        short = short["data"][0]
    granted = short.get("permissions") or []
    if isinstance(granted, str):
        granted = [p.strip() for p in granted.split(",") if p.strip()]
    long = request("GET", IG_LONG_LIVED_URL, params={
        "grant_type": "ig_exchange_token",
        "client_secret": settings.INSTAGRAM_APP_SECRET,
        "access_token": short["access_token"],
    })
    return {
        "access_token": long["access_token"],
        "expires_in": int(long.get("expires_in") or 0),
        "user_id": str(short.get("user_id", "")),
        "permissions": granted,
    }


def connect_instagram_account(company, user, token_data):
    granted = set(token_data["permissions"])
    if granted and not REQUIRED_SCOPES_IG.issubset(granted):
        missing = ", ".join(sorted(REQUIRED_SCOPES_IG - granted))
        raise OAuthError(f"Permissões obrigatórias não concedidas: {missing}.")
    client = GraphClient(token_data["access_token"], "https://graph.instagram.com")
    profile = client.get("me", fields=PROFILE_FIELDS)
    account_type = profile.get("account_type", "")
    if account_type and account_type.upper() not in ("BUSINESS", "MEDIA_CREATOR", "CREATOR"):
        raise OAuthError("A conta precisa ser profissional (Empresa ou Criador de conteúdo).")
    ig_id = str(profile.get("user_id") or profile.get("id"))
    _check_plan_limit(company, ig_id)
    now = timezone.now()
    account, _ = SocialAccount.objects.update_or_create(
        company=company, network=SocialAccount.NETWORK_INSTAGRAM, external_id=ig_id,
        defaults={
            "provider": SocialAccount.PROVIDER_INSTAGRAM_LOGIN,
            "app_scoped_id": str(profile.get("id", "")),
            "username": profile.get("username", ""),
            "name": profile.get("name", ""),
            "account_type": account_type,
            "profile_picture_url": profile.get("profile_picture_url", ""),
            "followers_count": profile.get("followers_count"),
            "follows_count": profile.get("follows_count"),
            "media_count": profile.get("media_count"),
            "access_token": token_data["access_token"],
            "token_obtained_at": now,
            "token_expires_at": now + timedelta(seconds=token_data["expires_in"]) if token_data["expires_in"] else None,
            "granted_scopes": sorted(granted) or list(settings.INSTAGRAM_SCOPES),
            "status": SocialAccount.STATUS_CONNECTED,
            "last_sync_at": now,
            "last_error": "",
            "connected_by": user,
        },
    )
    _subscribe_webhooks(account)
    return account


def _check_plan_limit(company, external_id):
    if not company.plan:
        return
    existing = SocialAccount.objects.filter(company=company).exclude(external_id=external_id)
    existing = existing.exclude(status=SocialAccount.STATUS_DISCONNECTED)
    if existing.count() >= company.plan.max_social_accounts:
        raise OAuthError(f"O plano atual permite até {company.plan.max_social_accounts} rede(s) social(is).")


def _subscribe_webhooks(account):
    """Inscreve a conta nos webhooks (Instagram Login). Falhas não bloqueiam a conexão."""
    if account.provider != SocialAccount.PROVIDER_INSTAGRAM_LOGIN:
        return
    try:
        fields = "comments,mentions"
        if account.has_scope("instagram_business_manage_messages", "instagram_manage_messages"):
            fields += ",messages"
        GraphClient.for_account(account).post("me/subscribed_apps", subscribed_fields=fields)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Não foi possível inscrever webhooks para %s: %s", account, exc)


def refresh_instagram_token(account):
    """Renova token de longa duração (Instagram Login). Token precisa ter >= 24h."""
    data = request("GET", IG_REFRESH_URL, params={"grant_type": "ig_refresh_token",
                                                 "access_token": account.access_token})
    now = timezone.now()
    account.access_token = data["access_token"]
    account.token_obtained_at = now
    if data.get("expires_in"):
        account.token_expires_at = now + timedelta(seconds=int(data["expires_in"]))
    account.status = SocialAccount.STATUS_CONNECTED
    account.last_error = ""
    account.save(update_fields=["access_token", "token_obtained_at", "token_expires_at", "status",
                                "last_error", "updated_at"])
    return account


# Facebook Login (para recursos que exigem esse fluxo) -------------------------

def facebook_authorize_url(state, via_page=False):
    """Facebook Login para Empresas. Com FACEBOOK_LOGIN_CONFIG_ID usa a configuração
    criada no painel da Meta (API do Instagram com login unificado). Com ``via_page``
    usa FACEBOOK_LOGIN_PAGE_CONFIG_ID (token de usuário; mensagens pela Página)."""
    if not settings.FACEBOOK_APP_ID:
        raise OAuthError("O Facebook Login não está configurado (FACEBOOK_APP_ID).")
    params = {
        "client_id": settings.FACEBOOK_APP_ID,
        "redirect_uri": facebook_redirect_uri(),
        "state": state,
        "response_type": "code",
    }
    config_id = settings.FACEBOOK_LOGIN_PAGE_CONFIG_ID if via_page else settings.FACEBOOK_LOGIN_CONFIG_ID
    if via_page and not config_id:
        raise OAuthError("A conexão via Página não está configurada (FACEBOOK_LOGIN_PAGE_CONFIG_ID).")
    if config_id:
        params.update(config_id=config_id, override_default_response_type="true")
    else:
        params["scope"] = ",".join(settings.FACEBOOK_SCOPES)
    return FB_DIALOG_URL.format(version=settings.META_GRAPH_API_VERSION) + "?" + urlencode(params)


def exchange_facebook_code(code):
    guard_code_reuse(code)
    url = FB_TOKEN_URL.format(version=settings.META_GRAPH_API_VERSION)
    data = request("GET", url, params={"client_id": settings.FACEBOOK_APP_ID,
                                       "client_secret": settings.FACEBOOK_APP_SECRET,
                                       "redirect_uri": facebook_redirect_uri(), "code": code})
    if not data.get("expires_in"):
        return data  # token de usuário do sistema (não expira)
    try:  # token de usuário comum: troca por um de longa duração
        return request("GET", url, params={"grant_type": "fb_exchange_token",
                                           "client_id": settings.FACEBOOK_APP_ID,
                                           "client_secret": settings.FACEBOOK_APP_SECRET,
                                           "fb_exchange_token": data["access_token"]})
    except MetaAPIError:
        return data


def _debug_token(token):
    app_token = f"{settings.FACEBOOK_APP_ID}|{settings.FACEBOOK_APP_SECRET}"
    data = request("GET", f"https://graph.facebook.com/{settings.META_GRAPH_API_VERSION}/debug_token",
                   params={"input_token": token, "access_token": app_token})
    return data.get("data", {})


IG_FIELDS = "id,username,name,profile_picture_url,followers_count,follows_count,media_count"


def _assigned_instagram_profiles(client):
    """O usuário de sistema do login unificado recebe contas, mesmo sem Página."""
    profiles = {}
    params = {"fields": "id,username", "limit": 100}
    seen = set()
    while True:
        result = client.get("me/assigned_instagram_accounts", **params)
        for item in result.get("data") or []:
            if item.get("id"):
                profiles[str(item["id"])] = item
        paging = result.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after")
        if not paging.get("next") or not after or after in seen:
            return profiles
        seen.add(after)
        params["after"] = after


PAGE_SCOPES = ("pages_show_list", "pages_messaging", "pages_read_engagement", "pages_manage_metadata")


def pages_from_granular_scopes(client, info):
    """Mapeia {ig_id: page_id} pelas Páginas listadas nos escopos granulares do token."""
    page_ids = []
    for gs in info.get("granular_scopes") or []:
        if gs.get("scope") in PAGE_SCOPES:
            page_ids += [str(t) for t in gs.get("target_ids") or [] if str(t) not in page_ids]
    found = {}
    for pid in page_ids:
        try:
            page = client.get(pid, fields="id,instagram_business_account{id}")
        except MetaAPIError as exc:
            logger.info("Página %s indisponível (código %s)", pid, exc.code)
            continue
        ig = (page.get("instagram_business_account") or {}).get("id")
        if ig:
            found[str(ig)] = str(page.get("id") or pid)
    return found


@transaction.atomic
def connect_facebook_accounts(company, user, token_data):
    """Descobre as contas profissionais do Instagram autorizadas no login.

    Funciona com token de usuário (via páginas) e com token de usuário do sistema
    gerado pelo login unificado (via assigned_instagram_accounts).
    """
    token = token_data["access_token"]
    client = GraphClient(token, "https://graph.facebook.com")
    info = _debug_token(token)
    granted = set(info.get("scopes") or [])
    if not granted.intersection({"instagram_basic", "instagram_business_basic"}) or not granted.intersection(
            {"instagram_content_publish", "instagram_business_content_publish"}):
        raise OAuthError("Permissões obrigatórias não concedidas (instagram_basic e instagram_content_publish).")
    expires_at = info.get("expires_at") or 0

    candidates = {}  # ig_id -> page_id
    assigned = {}
    discovery_error = None
    if info.get("type") == "SYSTEM_USER":
        # Token de usuário (conexão via Página) segue pelas Páginas, para gravar page_id.
        try:
            assigned = _assigned_instagram_profiles(client)
            candidates.update(dict.fromkeys(assigned, ""))
        except MetaAPIError as exc:
            discovery_error = exc.code or exc.status or "indisponível"
            logger.warning("Falha na consulta de contas atribuídas (código %s)", discovery_error)

    for gs in ([] if assigned else info.get("granular_scopes") or []):
        if gs.get("scope") in ("instagram_basic", "instagram_content_publish", "instagram_business_basic",
                               "instagram_business_content_publish"):
            for target in gs.get("target_ids") or []:
                candidates.setdefault(str(target), "")
    try:
        pages = {} if assigned else client.get("me/accounts", fields="id,instagram_business_account{id}", limit=100)
        for page in pages.get("data", []):
            ig = page.get("instagram_business_account")
            if ig:
                candidates[str(ig["id"])] = page["id"]
    except MetaAPIError as exc:
        logger.info("Consulta de páginas indisponível (código %s)", exc.code)
    if not assigned:
        # Páginas concedidas via portfólio empresarial não aparecem em me/accounts.
        for ig_id, page_id in pages_from_granular_scopes(client, info).items():
            if not candidates.get(ig_id):
                candidates[ig_id] = page_id

    connected = []
    now = timezone.now()
    for ig_id, page_id in candidates.items():
        try:
            ig = client.get(ig_id, fields=IG_FIELDS)
        except MetaAPIError as exc:
            logger.warning("Perfil completo indisponível (código %s)", exc.code)
            ig = {}
        if not ig.get("username"):
            ig = assigned.get(ig_id, {})
        if not ig.get("username"):
            try:
                ig = client.get(ig_id, fields="id,username")
            except MetaAPIError:
                continue
        if not ig.get("username"):
            continue
        _check_plan_limit(company, ig_id)
        acc, _ = SocialAccount.objects.update_or_create(
            company=company, network=SocialAccount.NETWORK_INSTAGRAM, external_id=ig_id,
            defaults={
                "provider": SocialAccount.PROVIDER_FACEBOOK_LOGIN, "page_id": page_id,
                "username": ig.get("username", ""), "name": ig.get("name", ""), "account_type": "BUSINESS",
                "profile_picture_url": ig.get("profile_picture_url", ""),
                "followers_count": ig.get("followers_count"), "follows_count": ig.get("follows_count"),
                "media_count": ig.get("media_count"), "access_token": token,
                "token_obtained_at": now,
                "token_expires_at": timezone.datetime.fromtimestamp(expires_at, tz=dt_timezone.utc) if expires_at else None,
                "granted_scopes": sorted(granted), "status": SocialAccount.STATUS_CONNECTED, "last_sync_at": now,
                "last_error": "", "connected_by": user,
            },
        )
        connected.append(acc)
    if not connected:
        if candidates:
            raise OAuthError("A Meta retornou ativos, mas não foi possível ler o perfil profissional do Instagram.")
        if discovery_error:
            raise OAuthError(f"A consulta de contas atribuídas falhou na Meta (código {discovery_error}).")
        raise OAuthError("A Meta não retornou contas do Instagram atribuídas ao aplicativo neste portfólio.")
    return connected


def sync_profile(account):
    client = GraphClient.for_account(account)
    if account.provider == SocialAccount.PROVIDER_INSTAGRAM_LOGIN:
        profile = client.get("me", fields=PROFILE_FIELDS)
    else:
        profile = client.get(account.external_id, fields="id,username,name,profile_picture_url,followers_count,"
                                                          "follows_count,media_count")
    for f in ("username", "name", "profile_picture_url", "followers_count", "follows_count", "media_count"):
        if f in profile:
            setattr(account, f, profile[f])
    if profile.get("account_type"):
        account.account_type = profile["account_type"]
    account.last_sync_at = timezone.now()
    account.status = SocialAccount.STATUS_CONNECTED
    account.last_error = ""
    account.save()
    return account


def handle_api_error_on_account(account, exc: MetaAPIError):
    if exc.is_auth_error:
        account.status = SocialAccount.STATUS_EXPIRED
        account.last_error = str(exc)
        account.save(update_fields=["status", "last_error", "updated_at"])
        from apps.notifications.services import notify_company

        notify_company(account.company, f"Reconecte o Instagram @{account.username}",
                       "O acesso à conta foi revogado ou expirou. Clique para reconectar.",
                       level="error", link=reverse("social_accounts:list"), email=True)
