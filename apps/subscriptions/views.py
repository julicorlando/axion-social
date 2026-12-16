from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.media_library.models import MediaAsset
from apps.social_accounts.models import SocialAccount

from .models import Invoice, Plan, Subscription


class PlanForm(forms.ModelForm):
    class Meta:
        model = Plan
        fields = ["name", "description", "monthly_price", "max_social_accounts", "max_users", "max_scheduled_posts",
                  "storage_mb", "ai_monthly_credits", "is_active", "is_public"]


class SubscriptionForm(forms.ModelForm):
    class Meta:
        model = Subscription
        fields = ["company", "plan", "status", "price", "started_at", "current_period_end", "notes"]
        widgets = {"started_at": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "current_period_end": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


class InvoiceForm(forms.ModelForm):
    class Meta:
        model = Invoice
        fields = ["subscription", "amount", "due_date", "status", "paid_at", "reference"]
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "paid_at": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


def _master(request):
    if not request.user.is_master:
        raise PermissionDenied


@company_required()
def my_plan(request):
    c = request.company
    return render(request, "subscriptions/mine.html", {
        "plan": c.plan, "storage_used": MediaAsset.storage_used(c), "storage_limit": c.storage_limit_bytes,
        "accounts": SocialAccount.objects.filter(company=c).exclude(status="DESCONECTADA").count(),
        "users": c.memberships.filter(is_active=True).count(),
        "subscription": c.subscriptions.first(),
    })


@login_required
def plans(request, pk=None):
    _master(request)
    obj = get_object_or_404(Plan, pk=pk) if pk else None
    form = PlanForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_action("master.plan_saved", request=request, obj=form.instance)
        messages.success(request, "Plano salvo.")
        return redirect("subscriptions:plans")
    return render(request, "subscriptions/plans.html", {"form": form, "obj": obj, "plans": Plan.objects.all()})


@login_required
def subscriptions(request):
    _master(request)
    form = SubscriptionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        sub = form.save()
        sub.company.plan = sub.plan
        sub.company.due_date = sub.current_period_end
        sub.company.save(update_fields=["plan", "due_date"])
        messages.success(request, "Assinatura registrada.")
        return redirect("subscriptions:subscriptions")
    return render(request, "subscriptions/subscriptions.html", {
        "form": form, "items": Subscription.objects.select_related("company", "plan")})


@login_required
def finance(request):
    _master(request)
    form = InvoiceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Fatura registrada.")
        return redirect("subscriptions:finance")
    today = timezone.now().date()
    Invoice.objects.filter(status="ABERTA", due_date__lt=today).update(status="VENCIDA")
    month = today.replace(day=1)
    return render(request, "subscriptions/finance.html", {
        "form": form, "invoices": Invoice.objects.select_related("subscription__company")[:100],
        "mrr": Subscription.objects.filter(status="ATIVA").aggregate(t=Sum("price"))["t"] or 0,
        "received": Invoice.objects.filter(status="PAGA", paid_at__gte=month).aggregate(t=Sum("amount"))["t"] or 0,
        "overdue": Invoice.objects.filter(status="VENCIDA").aggregate(t=Sum("amount"))["t"] or 0,
    })


@login_required
@require_POST
def invoice_paid(request, pk):
    _master(request)
    inv = get_object_or_404(Invoice, pk=pk)
    inv.status, inv.paid_at = "PAGA", timezone.now().date()
    inv.save(update_fields=["status", "paid_at"])
    messages.success(request, "Fatura marcada como paga.")
    return redirect("subscriptions:finance")
