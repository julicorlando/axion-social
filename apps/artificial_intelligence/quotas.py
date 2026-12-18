from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.models import Company, Membership

from .models import CreditLimit


class LimitForm(forms.Form):
    monthly = forms.IntegerField(min_value=0, max_value=2147483647, required=False)


@login_required
@require_POST
@transaction.atomic
def update(request, pk):
    if not request.user.is_master:
        raise PermissionDenied
    member = get_object_or_404(Membership, pk=pk, user__is_master=False)
    company = Company.objects.select_for_update().get(pk=member.company_id)
    form = LimitForm(request.POST)
    if "monthly" not in request.POST or not form.is_valid():
        messages.error(request, "Informe um número inteiro a partir de zero ou deixe em branco.")
    else:
        value = form.cleaned_data["monthly"]
        if value is None:
            CreditLimit.objects.filter(membership=member).delete()
        else:
            CreditLimit.objects.update_or_create(membership=member, defaults={"monthly": value})
        log_action("ai.quota", request=request, company=company, obj=member, data={"monthly": value})
        messages.success(request, f"Limite mensal atualizado para {member.user} em {company}.")
    return redirect("companies:master_users")
