from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError
from apps.social_accounts.models import SocialAccount

from . import messaging
from .forms import AutoReplyRuleForm
from .models import AutoReplyLog, AutoReplyRule, Conversation, InstagramComment, QuickReply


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
def direct_messages(request, pk=None):
    accounts = SocialAccount.objects.filter(company=request.company, status=SocialAccount.STATUS_CONNECTED)
    allowed = [a for a in accounts if a.is_usable and messaging.can_message(a)]
    convs = Conversation.objects.filter(company=request.company).select_related("social_account")
    if q := request.GET.get("q", "").strip():
        convs = convs.filter(participant_username__icontains=q)
    current = get_object_or_404(Conversation, pk=pk, company=request.company) if pk else convs.first()
    if pk and current and current.unread:
        Conversation.objects.filter(pk=current.pk).update(unread=0)
        current.unread = 0
    from apps.companies.roles import user_can

    from .workflow import INTENTS

    draft = request.session.get(f"draft_reply_{request.company.pk}_{current.pk}", "") if current else ""
    return render(request, "inbox/messages.html", {
        "accounts": accounts, "allowed": allowed, "conversations": convs[:100], "current": current,
        "thread": current.messages.all() if current else [],
        "quick": QuickReply.objects.filter(company=request.company),
        "draft": draft, "intents": INTENTS if user_can(request, "ai.use") else {},
    })


@company_required("inbox.reply")
@require_POST
def message_reply(request, pk):
    conv = get_object_or_404(Conversation, pk=pk, company=request.company)
    text = request.POST.get("text", "").strip()
    if text:
        try:
            messaging.reply_in_conversation(conv, text, request.user)
            request.session.pop(f"draft_reply_{request.company.pk}_{conv.pk}", None)
            log_action("inbox.dm_reply", request=request, obj=conv)
        except (messaging.MessagingError, MetaAPIError, MetaTimeoutError) as exc:
            messages.error(request, str(exc))
    return redirect("inbox:conversation", pk=conv.pk)


@company_required("inbox.view")
@require_POST
def messages_sync(request):
    n = 0
    attempted = False
    for acc in SocialAccount.objects.filter(company=request.company, status=SocialAccount.STATUS_CONNECTED):
        if not messaging.can_message(acc):
            messages.warning(request, f"@{acc.username}: permissão de mensagens não concedida.")
            continue
        attempted = True
        try:
            found = messaging.sync_conversations(acc)
            n += found
            if not found:
                messages.warning(request, f"@{acc.username}: a Meta não disponibilizou nenhuma conversa. "
                                 "Verifique a autorização de mensagens e o acesso de ferramentas conectadas no Instagram.")
        except (messaging.MessagingError, MetaAPIError, MetaTimeoutError) as exc:
            messages.error(request, f"@{acc.username}: {exc}")
    if n:
        messages.success(request, f"{n} conversa(s) sincronizada(s).")
    elif not attempted:
        messages.warning(request, "Nenhuma conta conectada com permissão de mensagens.")
    return redirect("inbox:messages")


@company_required("inbox.reply")
def automations(request, pk=None):
    rule = get_object_or_404(AutoReplyRule, pk=pk, company=request.company) if pk else None
    form = AutoReplyRuleForm(request.POST or None, instance=rule)
    if request.method == "POST":
        if request.POST.get("delete") and rule:
            rule.delete()
            messages.success(request, "Automação excluída.")
            return redirect("inbox:automations")
        if form.is_valid():
            obj = form.save(commit=False)
            obj.company = request.company
            obj.save()
            log_action("inbox.automation_saved", request=request, obj=obj)
            messages.success(request, "Automação salva.")
            return redirect("inbox:automations")
    return render(request, "inbox/automations.html", {
        "form": form, "rule": rule, "rules": AutoReplyRule.objects.filter(company=request.company),
        "logs": AutoReplyLog.objects.filter(rule__company=request.company).select_related("rule")[:30],
    })


@company_required("inbox.reply")
def moderation(request):
    from .forms import CommentModerationForm
    from .models import CommentModeration, InstagramComment
    from .moderation import reason_to_hide

    cfg, _ = CommentModeration.objects.get_or_create(company=request.company)
    form = CommentModerationForm(request.POST or None, instance=cfg)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_action("inbox.moderation_saved", request=request, obj=cfg)
        messages.success(request, "Moderação salva.")
        return redirect("inbox:moderation")
    recent = InstagramComment.objects.filter(company=request.company, is_own=False).order_by("-received_at")[:60]
    would_hide = [(c, reason_to_hide(cfg, c.text)) for c in recent]
    return render(request, "inbox/moderation.html", {
        "form": form, "cfg": cfg, "preview": [x for x in would_hide if x[1]][:15],
        "hidden": InstagramComment.objects.filter(company=request.company, is_hidden=True).order_by("-received_at")[:20],
    })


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
