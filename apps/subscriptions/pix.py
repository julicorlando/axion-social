import io
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

import qrcode
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.links import mercadopago as mp
from apps.links.models import LinkProfile, LinksSettings

from . import billing
from .models import PixCharge


def _owned(request, key):
    charge = get_object_or_404(PixCharge, key=key)
    if charge.profile_id:
        if charge.profile.user_id != request.user.pk:
            raise Http404
    elif not billing.customer_invoices(request).filter(pk=charge.invoice_id).exists():
        raise Http404
    return charge


def _open(charge):
    return (not charge.paid and charge.expires > timezone.now()
            and (charge.profile_id or charge.invoice.status in billing.OPEN))


@login_required
@require_POST
def start(request, pk=None):
    back = "subscriptions:bills" if pk else "links:premium"
    if not billing.ready():
        messages.error(request, "Pix indisponível. Consulte o financeiro.")
        return redirect(back)
    with transaction.atomic():
        if pk:
            inv = get_object_or_404(billing.customer_invoices(request).select_for_update(),
                                    pk=pk, status__in=billing.OPEN, amount__gt=0)
            target, amount = {"invoice": inv}, inv.amount
        else:
            profile = get_object_or_404(LinkProfile.objects.select_for_update(), user=request.user, is_suspended=False)
            amount = LinksSettings.get().premium_price
            if profile.is_premium or amount <= 0 or profile.subscriptions.exclude(status="cancelled").exists():
                messages.info(request, "Confira a assinatura existente antes de iniciar outro pagamento.")
                return redirect(back)
            target = {"profile": profile}
        now = timezone.now()
        charge = PixCharge.objects.filter(**target, amount=amount, expires__gt=now, paid=False).first()
        if not charge:
            charge = PixCharge.objects.create(**target, amount=amount, expires=now + timedelta(minutes=30))
    if not charge.payment_id:
        payload = {
            "transaction_amount": float(amount),
            "description": f"Axion Social - Fatura {pk}" if pk else "Axion Links Premium - 30 dias",
            "payment_method_id": "pix",
            "external_reference": f"axion-pix:{charge.key}",
            "payer": {"email": request.user.email},
            "date_of_expiration": charge.expires.isoformat(timespec="milliseconds"),
            "notification_url": settings.SITE_URL + reverse("subscriptions:mp_hook") + "?source_news=webhooks",
        }
        try:
            data = mp._req("POST", "/v1/payments", json=payload, headers={"X-Idempotency-Key": str(charge.key)})
        except mp.MercadoPagoError:
            data = {}
        code = ((data.get("point_of_interaction") or {}).get("transaction_data") or {}).get("qr_code")
        if not code or not re.fullmatch(r"[0-9]{1,30}", str(data.get("id"))):
            messages.error(request, "O Mercado Pago não gerou o Pix. Tente novamente ou consulte o financeiro.")
            return redirect(back)
        charge.payment_id, charge.code = str(data["id"]), code
        charge.save(update_fields=["payment_id", "code"])
        if data.get("status") == "approved":
            confirm(data)
    return redirect("subscriptions:pix", key=charge.pk)


@transaction.atomic
def confirm(data):
    match = re.fullmatch(r"axion-pix:([0-9a-f-]{36})", str(data.get("external_reference")))
    if not match or data.get("status") != "approved" or data.get("payment_method_id") != "pix":
        return False
    if data.get("currency_id") != "BRL" or data.get("transaction_amount_refunded", 0):
        return False
    try:
        amount = Decimal(str(data.get("transaction_amount")))
    except InvalidOperation:
        return False
    charge = PixCharge.objects.select_for_update().filter(payment_id=str(data.get("id"))).first()
    if not charge or str(charge.key) != match[1] or charge.paid or amount != charge.amount:
        return False
    if charge.invoice_id:
        if not billing.settle(charge.invoice_id, payment=data, pix_charge=charge):
            return False
    else:
        profile = LinkProfile.objects.select_for_update().get(pk=charge.profile_id)
        now = timezone.now()
        if not (profile.is_premium and profile.premium_until is None):
            profile.plan = LinkProfile.PLAN_PREMIUM
            profile.premium_until = max(now, profile.premium_until or now) + timedelta(days=30)
            profile.save(update_fields=["plan", "premium_until", "updated_at"])
    charge.paid = True
    charge.code = ""
    charge.save(update_fields=["paid", "code"])
    return True


@login_required
@never_cache
def detail(request, key):
    charge = _owned(request, key)
    if request.method == "POST" and not charge.paid and charge.payment_id:
        try:
            data = mp._req("GET", "/v1/payments/" + charge.payment_id)
            if str(data.get("id")) == charge.payment_id:
                confirm(data)
        except mp.MercadoPagoError:
            messages.error(request, "Consulta indisponível. Se já pagou, não repita o pagamento.")
        else:
            if not PixCharge.objects.filter(pk=key, paid=True).exists():
                messages.info(request, "Aguardando confirmação do Mercado Pago.")
        return redirect("subscriptions:pix", key=key)
    return render(request, "subscriptions/pix.html", {"charge": charge, "available": _open(charge)})


@login_required
@never_cache
def qr(request, key):
    charge = _owned(request, key)
    if not _open(charge) or not charge.code:
        raise Http404
    stream = io.BytesIO()
    qrcode.make(charge.code).save(stream, format="PNG")
    return HttpResponse(stream.getvalue(), content_type="image/png")
