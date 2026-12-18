import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.roles import user_can
from apps.links import mercadopago as mp
from apps.links.models import LinksSettings

from .models import BillingDetails, Invoice

OPEN = ("ABERTA", "VENCIDA")


def customer_invoices(request):
    if not request.company or not user_can(request, "billing.view"):
        raise PermissionDenied("Somente administradores e clientes da empresa podem acessar as faturas.")
    return Invoice.objects.filter(subscription__company=request.company)


def ready():
    cfg = LinksSettings.get()
    return bool(cfg.mp_access_token and cfg.mp_webhook_secret and settings.SITE_URL.startswith("https://"))


@never_cache
@login_required
def bills(request):
    items = customer_invoices(request).select_related("billing", "subscription__plan").defer("billing__boleto")
    return render(request, "subscriptions/bills.html", {
        "items": items, "ready": ready(), "today": timezone.localdate(),
        "pdf_ids": set(BillingDetails.objects.filter(invoice__in=items).exclude(boleto=b"").values_list("invoice_id", flat=True)),
    })


def pdf_bytes(upload):
    if upload.size > 5 * 1024 * 1024 or not upload.name.lower().endswith(".pdf"):
        raise ValueError
    data = upload.read()
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
        raise ValueError
    return data


@login_required
@require_POST
@transaction.atomic
def upload(request, pk):
    if not request.user.is_master:
        raise PermissionDenied
    inv = get_object_or_404(Invoice.objects.select_for_update(), pk=pk, status__in=OPEN)
    try:
        data = pdf_bytes(request.FILES["boleto"])
    except (KeyError, ValueError):
        messages.error(request, "Envie um boleto PDF de até 5 MB.")
    else:
        BillingDetails.objects.update_or_create(invoice=inv, defaults={"boleto": data})
        log_action("invoice.upload", request=request, company=inv.subscription.company, obj=inv)
        messages.success(request, "Boleto atualizado.")
    return redirect("subscriptions:finance")


@never_cache
@login_required
def download(request, pk):
    qs = Invoice.objects.all() if request.user.is_master else customer_invoices(request)
    inv = get_object_or_404(qs, pk=pk)
    if inv.status not in OPEN or not hasattr(inv, "billing") or not inv.billing.boleto:
        raise Http404
    response = HttpResponse(bytes(inv.billing.boleto), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="boleto-{pk}.pdf"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


def reference(inv):
    return f"axion-social:{inv.pk}:{inv.created_at.timestamp():.6f}"


def preference(inv, detail):
    now = timezone.now()
    if detail.checkout_url and detail.checkout_until and detail.checkout_until > now:
        return detail.checkout_url
    until = now + timedelta(hours=1)
    back = settings.SITE_URL + reverse("subscriptions:bills")
    payload = {
        "items": [{"id": str(inv.pk), "title": f"Axion Social • Fatura {inv.pk}",
                   "quantity": 1, "currency_id": "BRL", "unit_price": float(inv.amount)}],
        "external_reference": reference(inv),
        "back_urls": dict.fromkeys(("success", "pending", "failure"), back),
        "notification_url": settings.SITE_URL + reverse("subscriptions:mp_hook") + "?source_news=webhooks",
        "auto_return": "approved",
        "expires": True, "expiration_date_to": until.isoformat(timespec="milliseconds"),
        "expiration_date_from": now.isoformat(timespec="milliseconds"),
        "payment_methods": {"excluded_payment_types": [{"id": "ticket"}]},
    }
    data = mp._req("POST", "/checkout/preferences", json=payload)
    url = data.get("init_point", "")
    if urlsplit(url).hostname not in ("www.mercadopago.com.br", "www.mercadopago.com") or not url.startswith("https://"):
        raise mp.MercadoPagoError("Checkout indisponível.")
    detail.checkout_url, detail.checkout_until = url, until
    detail.save(update_fields=["checkout_url", "checkout_until"])
    return url


@login_required
@require_POST
@transaction.atomic
def checkout(request, pk):
    inv = get_object_or_404(customer_invoices(request).select_for_update(), pk=pk, status__in=OPEN, amount__gt=0)
    if ready():
        detail, _ = BillingDetails.objects.get_or_create(invoice=inv)
        try:
            return redirect(preference(inv, detail))
        except mp.MercadoPagoError:
            pass
    messages.error(request, "Não foi possível abrir o Mercado Pago. Tente novamente ou consulte o financeiro.")
    return redirect("subscriptions:bills")


@transaction.atomic
def settle(pk, *, request=None, payment=None, pix_charge=None):
    inv = Invoice.objects.select_for_update().filter(pk=pk, status__in=OPEN).first()
    if not inv:
        return False
    detail, _ = BillingDetails.objects.get_or_create(invoice=inv)
    if payment is not None:
        try:
            amount = Decimal(str(payment.get("transaction_amount")))
        except InvalidOperation:
            return False
        expected = f"axion-pix:{pix_charge.key}" if pix_charge else reference(inv)
        if (payment.get("status") != "approved" or payment.get("currency_id") != "BRL"
                or payment.get("external_reference") != expected or amount != inv.amount or inv.amount <= 0
                or not payment.get("id") or payment.get("transaction_amount_refunded", 0)):
            return False
        detail.payment_id = str(payment["id"])
        detail.method = payment.get("payment_method_id") or "Mercado Pago"
    else:
        if not request or not request.user.is_master:
            raise PermissionDenied
        detail.method = "Manual"
    detail.save(update_fields=["method", "payment_id"])
    inv.status, inv.paid_at = "PAGA", timezone.localdate()
    inv.save(update_fields=["status", "paid_at"])
    log_action("invoice.paid", request=request, company=inv.subscription.company, obj=inv, data={"method": detail.method})
    return True


@csrf_exempt
@require_POST
def hook(request):
    pid = request.GET.get("data.id", "")
    if request.GET.get("type") != "payment":
        return HttpResponse(status=200)
    if not re.fullmatch(r"[0-9]{1,30}", pid) or not ready() or not mp.valid_signature(request, pid):
        return HttpResponse(status=401)
    try:
        payment = mp._req("GET", "/v1/payments/" + pid)
    except mp.MercadoPagoError:
        return HttpResponse(status=502)
    if str(payment.get("id")) == pid and str(payment.get("external_reference")).startswith("axion-pix:"):
        from .pix import confirm

        confirm(payment)
        return HttpResponse(status=200)
    match = re.fullmatch(r"axion-social:([0-9]{1,18}):[0-9]+[.][0-9]{6}", payment.get("external_reference") or "")
    if match and str(payment.get("id")) == pid:
        settle(int(match[1]), payment=payment)
    return HttpResponse(status=200)


@login_required
@require_POST
def refresh(request, pk):
    inv = get_object_or_404(customer_invoices(request), pk=pk, status__in=OPEN)
    if ready():
        try:
            result = mp._req("GET", "/v1/payments/search", params={"external_reference": reference(inv),
                                                                  "status": "approved"})
            if any(settle(pk, payment=p) for p in result.get("results", [])):
                messages.success(request, "Pagamento confirmado pelo Mercado Pago.")
                return redirect("subscriptions:bills")
        except mp.MercadoPagoError:
            messages.error(request, "Não foi possível consultar o pagamento agora.")
            return redirect("subscriptions:bills")
    messages.info(request, "Pagamento ainda não confirmado. Se já pagou, não pague novamente.")
    return redirect("subscriptions:bills")
