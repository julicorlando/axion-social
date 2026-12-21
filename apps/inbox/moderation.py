"""Moderação automática de comentários (instagram_manage_comments → hide=true)."""
import logging
import re
import unicodedata

from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError

from .models import CommentModeration

logger = logging.getLogger(__name__)
LINK_RE = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(com|br|net|org|io|me|ly|shop|store|link|site)\b)", re.I)
PHONE_RE = re.compile(r"(\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[\s.-]?\d{4}")
MENTION_RE = re.compile(r"@[\w.]+")


def _norm(text):
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def reason_to_hide(cfg, text):
    """Motivo para esconder (str) ou None."""
    raw = text or ""
    t = _norm(raw)
    for w in cfg.words():
        nw = _norm(w)
        if nw and re.search(r"(?<!\w)" + re.escape(nw) + r"(?!\w)", t):
            return f"palavra proibida: “{w}”"
    if cfg.hide_links and LINK_RE.search(raw):
        return "link no comentário"
    if cfg.hide_phones and PHONE_RE.search(raw):
        return "telefone no comentário"
    if cfg.hide_mentions_spam and len(MENTION_RE.findall(raw)) >= 3:
        return "spam de marcações"
    return None


def moderate(account, comment):
    """Esconde o comentário se bater nas regras. Retorna o motivo quando escondeu."""
    if comment.is_own or comment.is_hidden:
        return None
    cfg = CommentModeration.objects.filter(company=account.company, active=True).first()
    if cfg is None:
        return None
    reason = reason_to_hide(cfg, comment.text)
    if not reason:
        return None
    try:
        GraphClient.for_account(account).post(comment.comment_id, hide="true")
    except (MetaAPIError, MetaTimeoutError) as exc:
        logger.warning("Não foi possível esconder o comentário %s: %s", comment.comment_id, exc)
        return None
    comment.is_hidden = True
    comment.save(update_fields=["is_hidden"])
    CommentModeration.objects.filter(pk=cfg.pk).update(hidden_count=cfg.hidden_count + 1)
    if cfg.notify:
        from django.urls import reverse

        from apps.notifications.services import notify_company

        try:
            notify_company(account.company, f"Comentário escondido em @{account.username}",
                           f"@{comment.username}: “{(comment.text or '')[:120]}” ({reason})", link=reverse("inbox:comments"))
        except Exception:  # noqa: BLE001
            logger.warning("Falha ao notificar moderação", exc_info=True)
    return reason
