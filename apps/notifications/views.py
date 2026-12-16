from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Notification


@login_required
def notification_list(request):
    qs = Notification.objects.filter(user=request.user)
    if request.company:
        qs = qs.filter(company=request.company) | qs.filter(company__isnull=True)
    page = Paginator(qs.order_by("-created_at"), 30).get_page(request.GET.get("page"))
    return render(request, "notifications/list.html", {"page": page})


@login_required
@require_POST
def mark_read(request, pk=None):
    qs = Notification.objects.filter(user=request.user, read_at__isnull=True)
    if pk:
        n = get_object_or_404(qs, pk=pk)
        n.read_at = timezone.now()
        n.save(update_fields=["read_at"])
        if n.link:
            return redirect(n.link)
    else:
        qs.update(read_at=timezone.now())
    return redirect("notifications:list")
