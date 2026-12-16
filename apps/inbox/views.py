from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError
from apps.social_accounts.models import SocialAccount

from .models import InstagramComment, QuickReply


@company_required("inbox.view")
def comments(request):
    qs = InstagramComment.objects.filter(company=request.company).select_related("social_account")
    if request.GET.get("pendentes") == "1":
        qs = qs.filter(replied=False, is_own=False)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "inbox/comments.html", {
        "page": page, "quick_replies": QuickReply.objects.filter(company=request.company),
        "accounts": SocialAccount.objects.filter(company=request.company, status=SocialAccount.STATUS_CONNECTED),
    })


@company_required("inbox.view")
@require_POST
def sync_comments(request):
    total = 0
    for acc in SocialAccount.objects.filter(company=request.company, status=SocialAccount.STATUS_CONNECTED):
        if not acc.has_scope("instagram_business_manage_comments", "instagram_manage_comments"):
            messages.warning(request, f"@{acc.username}: permissão de comentários não concedida.")
            continue
        client = GraphClient.for_account(acc)
        try:
            media = client.get(f"{acc.external_id}/media", fields="id", limit=15).get("data", [])
            for m in media:
                data = client.get(f"{m['id']}/comments", fields="id,text,username,timestamp,hidden,from", limit=50)
                for c in data.get("data", []):
                    InstagramComment.objects.update_or_create(
                        social_account=acc, comment_id=c["id"],
                        defaults={"company": request.company, "media_id": m["id"], "username": c.get("username", ""),
                                  "text": c.get("text", ""), "is_hidden": bool(c.get("hidden")),
                                  "commented_at": parse_datetime((c.get("timestamp") or "").replace("+0000", "+00:00")),
                                  "is_own": (c.get("from") or {}).get("id") == acc.external_id})
                    total += 1
        except (MetaAPIError, MetaTimeoutError) as exc:
            messages.error(request, f"@{acc.username}: {exc}")
    messages.success(request, f"{total} comentário(s) sincronizado(s).")
    return redirect("inbox:comments")


@company_required("inbox.reply")
@require_POST
def reply(request, pk):
    c = get_object_or_404(InstagramComment, pk=pk, company=request.company)
    text = request.POST.get("text", "").strip()
    if not text:
        messages.error(request, "Escreva a resposta.")
        return redirect("inbox:comments")
    try:
        GraphClient.for_account(c.social_account).post(f"{c.comment_id}/replies", message=text[:2200])
        c.replied = True
        c.save(update_fields=["replied"])
        log_action("inbox.replied", request=request, obj=c)
        messages.success(request, "Resposta publicada.")
    except (MetaAPIError, MetaTimeoutError) as exc:
        messages.error(request, f"Não foi possível responder: {exc}")
    return redirect("inbox:comments")


@company_required("inbox.reply")
@require_POST
def hide(request, pk):
    c = get_object_or_404(InstagramComment, pk=pk, company=request.company)
    try:
        GraphClient.for_account(c.social_account).post(c.comment_id, hide="false" if c.is_hidden else "true")
        c.is_hidden = not c.is_hidden
        c.save(update_fields=["is_hidden"])
        messages.success(request, "Comentário ocultado." if c.is_hidden else "Comentário reexibido.")
    except (MetaAPIError, MetaTimeoutError) as exc:
        messages.error(request, str(exc))
    return redirect("inbox:comments")


@company_required("inbox.view")
def direct_messages(request):
    accounts = SocialAccount.objects.filter(company=request.company)
    return render(request, "inbox/messages.html", {"accounts": accounts})


@company_required("inbox.reply")
def quick_replies(request):
    if request.method == "POST":
        if pk := request.POST.get("delete"):
            QuickReply.objects.filter(company=request.company, pk=pk).delete()
        elif request.POST.get("title") and request.POST.get("text"):
            QuickReply.objects.create(company=request.company, title=request.POST["title"][:80],
                                      text=request.POST["text"])
            messages.success(request, "Resposta rápida salva.")
        return redirect("inbox:quick_replies")
    return render(request, "inbox/quick_replies.html",
                  {"items": QuickReply.objects.filter(company=request.company)})
