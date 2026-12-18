"""Assinatura Premium do Link na bio via Mercado Pago (assinaturas sem plano associado / preapproval).

Fluxo:
1. ``create_checkout`` cria a assinatura (status ``pending``) e devolve o ``init_point`` do Mercado Pago.
2. A pessoa paga no checkout do Mercado Pago (cartão; cobrança recorrente mensal).
3. O webhook (``subscription_preapproval`` e ``subscription_authorized_payment``) sincroniza o status.
   Também sincronizamos no retorno (``back_url``) e numa tarefa diária, para não depender só do webhook.
"""
import hashlib
import hmac
import logging
from datetime import timedelta

import httpx
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import LinkPayment, LinkProfile, LinksSettings, LinkSubscription

logger = logging.getLogger(__name__)
API = "https://api.mercadopago.com"
PAID = {"approved", "processed", "accredited"}


class MercadoPagoError(Exception):
    pass


def _client(cfg=None):
    cfg = cfg or LinksSettings.get()
    if not cfg.mp_access_token:
        raise MercadoPagoError("O Mercado Pago ainda não foi configurado pelo administrador.")
    return httpx.Client(base_url=API, timeout=25, headers={
        "Authorization": f"Bearer {cfg.mp_access_token}", "Content-Type": "application/json"})


def _req(method, path, **kw):
    try:
        with _client() as c:
            r = c.request(method, path, **kw)
    except httpx.HTTPError as exc:
        raise MercadoPagoError(f"Mercado Pago indisponível: {exc}") from exc
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400:
        msg = data.get("message") or data.get("error") or f"HTTP {r.status_code}"
        raise MercadoPagoError(f"Mercado Pago recusou: {msg}")
    return data


def _dt(value):
    return parse_datetime(value) if isinstance(value, str) and value else None


def create_checkout(profile):
    cfg = LinksSettings.get()
    payload = {
        "reason": "Axion Links Premium — link na bio sem anúncios",
        "external_reference": f"links:{profile.pk}",
        "payer_email": profile.user.email,
        "auto_recurring": {"frequency": 1, "frequency_type": "months",
                           "transaction_amount": float(cfg.premium_price), "currency_id": "BRL"},
        "back_url": settings.SITE_URL + reverse("links:premium_return"),
        "status": "pending",
    }
    data = _req("POST", "/preapproval", json=payload)
    if not data.get("id") or not data.get("init_point"):
        raise MercadoPagoError("Resposta inesperada do Mercado Pago.")
    sub, _ = LinkSubscription.objects.update_or_create(
        preapproval_id=str(data["id"]),
        defaults={"profile": profile, "status": data.get("status", "pending"), "amount": cfg.premium_price,
                  "init_point": data["init_point"], "payer_email": profile.user.email, "raw": data})
    return sub


def apply_preapproval(data):
    """Atualiza assinatura e plano a partir do objeto preapproval do Mercado Pago."""
    pid = str(data.get("id") or "")
    ref = str(data.get("external_reference") or "")
    sub = LinkSubscription.objects.select_related("profile").filter(preapproval_id=pid).first()
    if sub is None:
        if not ref.startswith("links:") or not ref[6:].isdigit():
            return None
        profile = LinkProfile.objects.filter(pk=int(ref[6:])).first()
        if profile is None:
            return None
        sub = LinkSubscription.objects.create(profile=profile, preapproval_id=pid, amount=LinksSettings.get().premium_price)
    status = data.get("status") or sub.status
    sub.status = status if status in dict(LinkSubscription.STATUS_CHOICES) else sub.status
    nxt = _dt((data.get("next_payment_date") or ""))
    if nxt:
        sub.next_payment_date = nxt
    sub.payer_email = (data.get("payer_email") or sub.payer_email or "")[:254]
    sub.raw = data
    sub.save()
    _refresh_plan(sub)
    return sub


def _refresh_plan(sub):
    profile = sub.profile
    if profile.premium_manual:
        return
    grace = timedelta(days=LinksSettings.get().grace_days)
    now = timezone.now()
    if sub.status == "authorized":
        until = (sub.next_payment_date or now + timedelta(days=31)) + grace
        profile.plan, profile.premium_until = LinkProfile.PLAN_PREMIUM, max(until, profile.premium_until or now)
    elif sub.status in ("cancelled", "paused"):
        # Mantém até o fim do período já pago.
        if profile.plan == LinkProfile.PLAN_PREMIUM and (profile.premium_until is None or profile.premium_until > now):
            profile.premium_until = min(profile.premium_until or now, (sub.next_payment_date or now))
    profile.save(update_fields=["plan", "premium_until", "updated_at"])


def apply_authorized_payment(data):
    pid = str(data.get("preapproval_id") or "")
    sub = LinkSubscription.objects.select_related("profile").filter(preapproval_id=pid).first()
    if sub is None:
        return None
    payment = data.get("payment") or {}
    status = str(payment.get("status") or data.get("status") or "")
    paid_at = _dt(data.get("debit_date") or data.get("date_created")) or timezone.now()
    LinkPayment.objects.update_or_create(
        payment_id=str(data.get("id")),
        defaults={"subscription": sub, "status": status[:30], "amount": data.get("transaction_amount") or 0,
                  "paid_at": paid_at if status in PAID else None, "raw": data})
    if status in PAID:
        sub.last_payment_at = paid_at
        sub.status = "authorized"
        sub.save(update_fields=["last_payment_at", "status", "updated_at"])
        _refresh_plan(sub)
    return sub


def sync_preapproval(preapproval_id):
    return apply_preapproval(_req("GET", f"/preapproval/{preapproval_id}"))


def sync_authorized_payment(payment_id):
    return apply_authorized_payment(_req("GET", f"/authorized_payments/{payment_id}"))


def cancel(sub):
    data = _req("PUT", f"/preapproval/{sub.preapproval_id}", json={"status": "cancelled"})
    return apply_preapproval(data or {"id": sub.preapproval_id, "status": "cancelled"})


def valid_signature(request, data_id):
    """Valida o cabeçalho x-signature (HMAC SHA-256) quando a assinatura secreta está configurada."""
    secret = LinksSettings.get().mp_webhook_secret
    if not secret:
        return True
    header = request.headers.get("x-signature", "")
    parts = dict(p.split("=", 1) for p in header.replace(" ", "").split(",") if "=" in p)
    ts, v1 = parts.get("ts", ""), parts.get("v1", "")
    if not ts or not v1:
        return False
    manifest = f"id:{str(data_id).lower()};request-id:{request.headers.get('x-request-id', '')};ts:{ts};"
    expected = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, v1)
