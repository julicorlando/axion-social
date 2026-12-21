import base64
import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.core.utils import absolute_url, random_token, sha256
from apps.social_accounts.models import SocialAccount

from . import oauth
from .client import MetaAPIError, MetaTimeoutError
from .models import DataDeletionRequest, WebhookEvent

logger = logging.getLogger(__name__)


# Conexão (OAuth) ---------------------------------------------------------------

@company_required("social.connect")
def connect(request):
    if not settings.INSTAGRAM_APP_ID and settings.FACEBOOK_APP_ID:
        # Apps novos da Meta usam a API do Instagram com login unificado (Facebook Login para Empresas)
        return redirect("instagram:facebook_connect")
    try:
        state = oauth.create_state(request.user, request.company, "instagram")
        return redirect(oauth.instagram_authorize_url(state))
    except oauth.OAuthError as exc:
        messages.error(request, str(exc))
        return redirect("social_accounts:list")


@company_required("social.connect")
def connect_facebook(request):
    try:
        state = oauth.create_state(request.user, request.company, "facebook")
        return redirect(oauth.facebook_authorize_url(state))
    except oauth.OAuthError as exc:
        messages.error(request, str(exc))
        return redirect("social_accounts:list")


@company_required("social.connect")
def connect_facebook_page(request):
    try:
        state = oauth.create_state(request.user, request.company, "facebook")
        return redirect(oauth.facebook_authorize_url(state, via_page=True))
    except oauth.OAuthError as exc:
        messages.error(request, str(exc))
        return redirect("social_accounts:list")


def _callback_error(request, msg):
    messages.error(request, msg)
    return redirect("social_accounts:list")


@company_required("social.connect")
def callback(request):
    if request.GET.get("error"):
        return _callback_error(request, "Conexão cancelada ou negada no Instagram.")
    try:
        company = oauth.consume_state(request.GET.get("state"), request.user, "instagram")
        code = request.GET.get("code")
        if not code:
            raise oauth.OAuthError("Código de autorização ausente.")
        token = oauth.exchange_instagram_code(code)
        account = oauth.connect_instagram_account(company, request.user, token)
    except oauth.OAuthError as exc:
        return _callback_error(request, str(exc))
    except (MetaAPIError, MetaTimeoutError) as exc:
        logger.warning("Erro no callback do Instagram: %s", exc)
        return _callback_error(request, f"A Meta retornou um erro: {exc}")
    log_action("social.connected", request=request, company=company, obj=account,
               data={"username": account.username, "provider": account.provider})
    _import_history([account])
    messages.success(request, f"Instagram @{account.username} conectado com sucesso.")
    return redirect("social_accounts:list")


@company_required("social.connect")
def facebook_callback(request):
    from .models import OAuthState

    if OAuthState.objects.filter(state=request.GET.get("state") or "-", provider="ads").exists():
        from apps.ads.views import oauth_callback  # mesma URL de retorno, fluxo de anúncios

        return oauth_callback(request)
    if request.GET.get("error"):
        return _callback_error(request, "Conexão cancelada ou negada no Facebook.")
    try:
        company = oauth.consume_state(request.GET.get("state"), request.user, "facebook")
        token = oauth.exchange_facebook_code(request.GET.get("code", ""))
        accounts = oauth.connect_facebook_accounts(company, request.user, token)
    except oauth.OAuthError as exc:
        return _callback_error(request, str(exc))
    except (MetaAPIError, MetaTimeoutError) as exc:
        return _callback_error(request, f"A Meta retornou um erro: {exc}")
    for acc in accounts:
        log_action("social.connected", request=request, company=company, obj=acc,
                   data={"username": acc.username, "provider": acc.provider})
    _import_history(accounts)
    messages.success(request, "Conectado: " + ", ".join(f"@{a.username}" for a in accounts))
    return redirect("social_accounts:list")


@company_required("social.connect")
@require_POST
def sync(request, pk):
    acc = get_object_or_404(SocialAccount, pk=pk, company=request.company)
    try:
        oauth.sync_profile(acc)
        messages.success(request, f"@{acc.username} sincronizada.")
    except MetaAPIError as exc:
        oauth.handle_api_error_on_account(acc, exc)
        messages.error(request, f"Erro ao sincronizar: {exc}")
    except MetaTimeoutError as exc:
        messages.error(request, str(exc))
    return redirect("social_accounts:list")


@company_required("social.connect")
@require_POST
def disconnect(request, pk):
    acc = get_object_or_404(SocialAccount, pk=pk, company=request.company)
    acc.mark_disconnected("Desconectada pelo usuário")
    log_action("social.disconnected", request=request, obj=acc, data={"username": acc.username})
    messages.success(request, f"@{acc.username} desconectada. O token foi apagado.")
    return redirect("social_accounts:list")


# Webhooks ----------------------------------------------------------------------

def _valid_signature(request):
    header = request.headers.get("X-Hub-Signature-256", "")
    if not header.startswith("sha256="):
        return False
    for secret in filter(None, [settings.INSTAGRAM_APP_SECRET, settings.FACEBOOK_APP_SECRET]):
        expected = hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, header[7:]):
            return True
    return False


def _webhook_account(entry_id):
    """Nunca entregue eventos a uma empresa desconectada ou ambígua."""
    if not entry_id:
        return None
    candidates = SocialAccount.objects.filter(
        external_id=entry_id, network=SocialAccount.NETWORK_INSTAGRAM,
        status=SocialAccount.STATUS_CONNECTED,
    ).select_related("company")
    now = timezone.now()
    eligible = [
        acc for acc in candidates
        if acc.is_usable and acc.company.is_operational
        and (not acc.token_expires_at or acc.token_expires_at > now)
    ]
    if len(eligible) != 1:
        if len(eligible) > 1:
            logger.warning("Webhook ignorado: mais de uma empresa vinculada a uma conta ativa.")
        return None
    return eligible[0]


@csrf_exempt
@require_http_methods(["GET", "POST"])
def webhook(request):
    if request.method == "GET":
        if (request.GET.get("hub.mode") == "subscribe" and settings.META_WEBHOOK_VERIFY_TOKEN
                and hmac.compare_digest(request.GET.get("hub.verify_token", ""), settings.META_WEBHOOK_VERIFY_TOKEN)):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponseForbidden("Token de verificação inválido.")

    if not _valid_signature(request):
        logger.warning("Webhook com assinatura inválida")
        return HttpResponseForbidden("Assinatura inválida.")
    try:
        payload = json.loads(request.body)
    except ValueError:
        return HttpResponseBadRequest("JSON inválido.")
    obj = payload.get("object", "")
    stored = 0
    for entry in payload.get("entry", []):
        entry_id = str(entry.get("id", ""))
        account = _webhook_account(entry_id)
        changes = entry.get("changes") or [{"field": "messaging", "value": m} for m in entry.get("messaging", [])]
        for change in changes:
            body = {"entry_id": entry_id, "time": entry.get("time"), "change": change}
            key = sha256(json.dumps(body, sort_keys=True))
            _, created = WebhookEvent.objects.get_or_create(dedup_key=key, defaults={
                "object_type": obj, "field": change.get("field", ""), "entry_id": entry_id,
                "company": account.company if account else None, "social_account": account,
                "payload": body if account else {"entry_id": entry_id, "field": change.get("field", "")},
                "status": "PENDENTE" if account else "IGNORADO",
            })
            stored += int(created)
    if stored:
        from .tasks import process_pending_webhooks

        try:
            process_pending_webhooks.delay()
        except Exception:  # noqa: BLE001 — o beat processa depois
            logger.warning("Fila indisponível; webhooks serão processados pelo agendador.")
    return JsonResponse({"recebidos": stored})


# Exclusão de dados / desautorização ------------------------------------------

def parse_signed_request(signed_request):
    try:
        sig_b64, payload_b64 = signed_request.split(".", 1)
        pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
        sig = base64.urlsafe_b64decode(pad(sig_b64))
        payload = json.loads(base64.urlsafe_b64decode(pad(payload_b64)))
    except (ValueError, json.JSONDecodeError):
        return None
    for secret in filter(None, [settings.INSTAGRAM_APP_SECRET, settings.FACEBOOK_APP_SECRET]):
        expected = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).digest()
        if hmac.compare_digest(sig, expected):
            return payload
    return None


def _erase_external_user(external_user_id):
    accounts = SocialAccount.objects.filter(external_id=external_user_id) | SocialAccount.objects.filter(
        app_scoped_id=external_user_id)
    accounts = list(accounts.distinct())
    for acc in accounts:
        from apps.analytics.models import AccountInsightSnapshot, MediaInsight
        from apps.inbox.models import Conversation, InstagramComment

        AccountInsightSnapshot.objects.filter(social_account=acc).delete()
        MediaInsight.objects.filter(social_account=acc).delete()
        InstagramComment.objects.filter(social_account=acc).delete()
        Conversation.objects.filter(social_account=acc).delete()  # mensagens do Direct (cascata)
        WebhookEvent.objects.filter(social_account=acc).delete()
        acc.mark_disconnected("Dados excluídos a pedido do usuário via Meta")
        acc.profile_picture_url = ""
        acc.name = ""
        acc.followers_count = acc.follows_count = acc.media_count = None
        acc.save()
        log_action("meta.data_deleted", company=acc.company, obj=acc)
    return len(accounts)


@csrf_exempt
@require_POST
def data_deletion_callback(request):
    payload = parse_signed_request(request.POST.get("signed_request", ""))
    if not payload or not payload.get("user_id"):
        return HttpResponseBadRequest("signed_request inválido.")
    user_id = str(payload["user_id"])
    affected = _erase_external_user(user_id)
    code = random_token(12)[:20]
    DataDeletionRequest.objects.create(confirmation_code=code, external_user_id=user_id, accounts_affected=affected,
                                       completed_at=timezone.now())
    return JsonResponse({"url": absolute_url(reverse("meta_deletion_status", args=[code])),
                         "confirmation_code": code})


@csrf_exempt
@require_POST
def deauthorize_callback(request):
    payload = parse_signed_request(request.POST.get("signed_request", ""))
    if not payload or not payload.get("user_id"):
        return HttpResponseBadRequest("signed_request inválido.")
    uid = str(payload["user_id"])
    for acc in SocialAccount.objects.filter(external_id=uid) | SocialAccount.objects.filter(app_scoped_id=uid):
        acc.mark_disconnected("Aplicativo removido pelo usuário no Instagram/Facebook")
        from apps.notifications.services import notify_company

        notify_company(acc.company, f"@{acc.username} removeu o acesso do Axion Social",
                       "A conta foi desconectada. Reconecte para continuar publicando.", level="warning",
                       link=reverse("social_accounts:list"))
    return HttpResponse("ok")


def deletion_status(request, code):
    req = get_object_or_404(DataDeletionRequest, confirmation_code=code)
    return render(request, "public/deletion_status.html", {"req": req})


def _import_history(accounts):
    """Importa as publicações existentes e o histórico de métricas em segundo plano."""
    from apps.analytics.tasks import backfill_account_task, quick_sync_company

    for acc in accounts:
        try:
            backfill_account_task.delay(acc.pk)
            quick_sync_company.delay(acc.company_id)
        except Exception:  # noqa: BLE001 — o agendador cobre depois
            logger.warning("Fila indisponível para importar o histórico de @%s", acc.username)
