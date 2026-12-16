from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import render

from apps.companies.mixins import company_required
from apps.companies.roles import user_can

from .models import AuditLog


@company_required()
def audit_list(request):
    if request.user.is_master and request.GET.get("escopo") == "global":
        qs = AuditLog.objects.all()
    elif user_can(request, "audit.view"):
        qs = AuditLog.objects.filter(company=request.company)
    else:
        raise PermissionDenied
    if a := request.GET.get("acao"):
        qs = qs.filter(action__icontains=a)
    page = Paginator(qs.select_related("user", "company"), 50).get_page(request.GET.get("page"))
    return render(request, "audit/list.html", {"page": page})
