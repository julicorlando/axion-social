"""Regras do Repost de clientes (marcações em stories → repost com moldura e autorização no direct)."""
import io
import logging
import unicodedata
from urllib.parse import urlparse

import httpx
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from apps.core import emoji_text as emoji
from apps.designer.render import FONT_DIR
from apps.media_library.models import MediaAsset
from apps.media_library.services import UploadError, create_asset_from_bytes

from .models import ClientRepost, RepostSettings

logger = logging.getLogger(__name__)

STORY = (1080, 1920)
MAX_DOWNLOAD = 60 * 1024 * 1024
# A Meta entrega a mídia marcada por estes domínios; qualquer outro endereço é ignorado.
ALLOWED_HOSTS = ("fbsbx.com", "fbcdn.net", "cdninstagram.com", "instagram.com", "facebook.com")
YES = ("sim", "pode", "claro", "autorizo", "autorizado", "pode sim", "com certeza", "ok", "pode repostar", "s",
       "yes", "uhum", "aham", "pode postar", "claro que sim", "lógico", "logico", "manda", "bora")
NO = ("nao", "não", "n", "prefiro que nao", "melhor nao", "nao pode", "nao autorizo", "no")


class RepostError(Exception):
    pass


def settings_for(account):
    cfg, _ = RepostSettings.objects.get_or_create(social_account=account)
    return cfg


def _norm(text):
    text = unicodedata.normalize("NFKD", (text or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() or c.isspace() else " " for c in text).split())


def classify_answer(text):
    """'sim' / 'nao' / None. Só respostas curtas e claras contam como decisão."""
    raw = (text or "").strip()
    if raw and all(ch in "👍👍🏻👍🏼👍🏽👍🏾👍🏿❤️💕💖😍🥰✅ " for ch in raw):
        return "sim"
    t = _norm(text)
    if not t or len(t) > 60:
        return None
    no = {_norm(x) for x in NO}
    yes = {_norm(x) for x in YES}
    words = t.split()
    if t in no or words[0] in ("nao", "n") or "nao autorizo" in t or "nao pode" in t:
        return "nao"
    if t in yes or words[0] in ("sim", "pode", "claro", "autorizo", "ok", "s") or "pode sim" in t:
        return "sim"
    return None


def _valid_media_url(url):
    try:
        u = urlparse(url or "")
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


# ------------------------------------------------------------------ entrada (webhook)

def register_mention(account, conversation, sender_id, username, message_id, media_url):
    """Chamado quando chega uma marcação em story. Idempotente por mensagem."""
    cfg = settings_for(account)
    if not cfg.active:
        return None
    url = media_url if _valid_media_url(media_url) else ""
    repost, created = ClientRepost.objects.get_or_create(
        social_account=account, message_id=message_id,
        defaults={"company": account.company, "conversation": conversation, "participant_id": sender_id,
                  "participant_username": username or (conversation.participant_username if conversation else ""),
                  "media_url": url})
    if created:
        from .tasks import process_new_mention

        transaction.on_commit(lambda: process_new_mention.delay(repost.pk))
    return repost


def process_new_mention(repost):
    """Baixa a mídia e, se configurado, pede autorização."""
    try:
        download_media(repost)
    except RepostError as exc:
        repost.error = str(exc)[:500]
        repost.save(update_fields=["error", "updated_at"])
    cfg = settings_for(repost.social_account)
    if cfg.auto_request and repost.status == ClientRepost.NEW:
        try:
            request_permission(repost)
        except RepostError as exc:
            repost.error = str(exc)[:500]
            repost.save(update_fields=["error", "updated_at"])
    _notify(repost, f"@{repost.handle} marcou @{repost.social_account.username} num story",
            "A mídia já está salva. " + ("Pedimos autorização no direct." if repost.status == ClientRepost.REQUESTED
                                         else "Peça autorização para repostar."))


def download_media(repost):
    if repost.asset_id:
        return repost.asset
    if not repost.media_url:
        raise RepostError("A Meta não enviou o link da mídia marcada.")
    try:
        with httpx.Client(timeout=40, follow_redirects=True) as client:
            r = client.get(repost.media_url)
    except httpx.HTTPError as exc:
        raise RepostError(f"Não foi possível baixar a mídia: {exc}") from exc
    if r.status_code != 200 or not r.content:
        raise RepostError(f"A Meta recusou o download da mídia (HTTP {r.status_code}). O link pode ter expirado.")
    if len(r.content) > MAX_DOWNLOAD:
        raise RepostError("Mídia grande demais para importar.")
    ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "video/mp4": "mp4",
           "video/quicktime": "mov"}.get(ctype)
    if ext is None:
        ext = "mp4" if r.content[4:8] == b"ftyp" else "jpg"
    try:
        asset = create_asset_from_bytes(repost.company, r.content, f"marcacao-{repost.handle}-{repost.pk}.{ext}", None,
                                        category="fotografia", title=f"Marcação de @{repost.handle}")
    except UploadError as exc:
        raise RepostError(str(exc)) from exc
    repost.asset = asset
    repost.error = ""
    repost.save(update_fields=["asset", "error", "updated_at"])
    return asset


def request_permission(repost, user=None):
    from apps.inbox import messaging

    conv = repost.conversation
    if conv is None:
        raise RepostError("Conversa do direct não encontrada.")
    if not messaging.can_message(repost.social_account):
        raise RepostError("A conta não tem a permissão de mensagens da Meta.")
    cfg = settings_for(repost.social_account)
    try:
        messaging.reply_in_conversation(conv, cfg.render(cfg.request_text, repost.handle), user=user, automated=user is None)
    except Exception as exc:  # noqa: BLE001 — janela de 24 h fechada ou erro da Meta
        raise RepostError(str(exc)[:300]) from exc
    repost.status = ClientRepost.REQUESTED
    repost.requested_at = timezone.now()
    repost.save(update_fields=["status", "requested_at", "updated_at"])


def handle_reply(account, conversation, text):
    """Resposta no direct a um pedido de autorização. Retorna True se a mensagem foi usada aqui."""
    repost = (ClientRepost.objects.filter(social_account=account, conversation=conversation,
                                          status=ClientRepost.REQUESTED,
                                          requested_at__gte=timezone.now() - timezone.timedelta(days=7))
              .order_by("-requested_at").first())
    if repost is None:
        return False
    answer = classify_answer(text)
    if answer is None:
        return False
    cfg = settings_for(account)
    repost.answered_at = timezone.now()
    repost.answer = (text or "")[:300]
    from apps.inbox import messaging

    if answer == "nao":
        repost.status = ClientRepost.DECLINED
        repost.save(update_fields=["status", "answered_at", "answer", "updated_at"])
        _safe_reply(messaging, conversation, cfg.render(cfg.declined_text, repost.handle))
        return True
    repost.status = ClientRepost.AUTHORIZED
    repost.save(update_fields=["status", "answered_at", "answer", "updated_at"])
    _safe_reply(messaging, conversation, cfg.render(cfg.thanks_text, repost.handle))
    if cfg.auto_create:
        try:
            create_repost(repost)
        except RepostError as exc:
            repost.error = str(exc)[:500]
            repost.save(update_fields=["error", "updated_at"])
    _notify(repost, f"@{repost.handle} autorizou o repost",
            "O story de repost foi para aprovação." if repost.status == ClientRepost.CREATED
            else "Monte o repost na tela Repost de clientes.")
    return True


def _safe_reply(messaging, conversation, text):
    if not text:
        return
    try:
        messaging.reply_in_conversation(conversation, text, automated=True)
    except Exception:  # noqa: BLE001 — agradecer é opcional
        logger.warning("Não foi possível responder no direct da conversa %s", conversation.pk, exc_info=True)


# ------------------------------------------------------------------ montagem do repost

def _hex(color, default=(122, 34, 56)):
    try:
        c = color.lstrip("#")
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except (AttributeError, ValueError):
        return default


def _font(name, size):
    try:
        return ImageFont.truetype(str(FONT_DIR / name), size)
    except OSError:
        return ImageFont.load_default(size)


def _open_asset_image(asset):
    field = asset.publish_file or asset.file
    field.open("rb")
    try:
        im = Image.open(io.BytesIO(field.read()))
        im = ImageOps.exif_transpose(im)
        return im.convert("RGBA")
    finally:
        field.close()


def _cover(im, size):
    w, h = size
    s = max(w / im.width, h / im.height)
    im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
    left, top = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((left, top, left + w, top + h))


def compose_story(photo, username, cfg, company):
    """Story 1080×1920: fundo da marca, foto da cliente em moldura arredondada e crédito com o @."""
    W, H = STORY
    accent, text_color = _hex(cfg.accent_color, (196, 155, 88)), _hex(cfg.text_color)
    if cfg.frame_id:
        bg = _cover(_open_asset_image(cfg.frame).convert("RGB"), STORY)
    else:
        bg = _cover(photo.convert("RGB"), STORY).filter(ImageFilter.GaussianBlur(40))
        tint = Image.new("RGB", STORY, _hex(company.light_color, (250, 240, 240)))
        bg = Image.blend(bg, tint, 0.55)
    canvas = bg.convert("RGBA")
    top = 300 if cfg.logo_id else 170
    box_w, box_h = 860, 1300 - (top - 170)
    ph = photo.copy()
    ph.thumbnail((box_w, box_h), Image.LANCZOS)
    x, y = (W - ph.width) // 2, top + (box_h - ph.height) // 2
    shadow = Image.new("L", STORY, 0)
    ImageDraw.Draw(shadow).rounded_rectangle([x, y + 14, x + ph.width, y + ph.height + 14], 36, fill=110)
    canvas.paste(Image.new("RGBA", STORY, (60, 30, 40, 255)), (0, 0), shadow.filter(ImageFilter.GaussianBlur(24)))
    mask = Image.new("L", ph.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, ph.width - 1, ph.height - 1], 32, fill=255)
    canvas.paste(ph, (x, y), mask)
    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle([x - 12, y - 12, x + ph.width + 12, y + ph.height + 12], 42, outline=accent + (255,), width=4)
    if cfg.logo_id:
        logo = _open_asset_image(cfg.logo)
        logo.thumbnail((300, 230), Image.LANCZOS)
        canvas.alpha_composite(logo, ((W - logo.width) // 2, 50))
    credit = cfg.render(cfg.credit_text, username) or f"@{username}"
    f = _font("Poppins-Bold.ttf", 44)
    tw = emoji.length(d, credit, font=f)
    cy = y + ph.height + 70
    d.rounded_rectangle([(W - tw) / 2 - 44, cy, (W + tw) / 2 + 44, cy + 92], 46, fill=text_color + (255,))
    emoji.text(d, (W / 2, cy + 46), credit, font=f, fill=(255, 255, 255), anchor="mm")
    sub = _font("Inter-Medium.otf", 30)
    emoji.text(d, (W / 2, cy + 140), "Obrigada pelo carinho!", font=sub, fill=text_color, anchor="mm")
    out = io.BytesIO()
    canvas.convert("RGB").save(out, "JPEG", quality=92)
    return out.getvalue()


def create_repost(repost, user=None):
    """Monta o story de repost e manda para aprovação."""
    from apps.publications import services as pub_services
    from apps.publications.models import PostType, Publication, PublicationMedia

    if repost.publication_id:
        return repost.publication
    asset = repost.asset or download_media(repost)
    cfg = settings_for(repost.social_account)
    if asset.kind == MediaAsset.KIND_IMAGE:
        try:
            data = compose_story(_open_asset_image(asset), repost.handle, cfg, repost.company)
        except (OSError, ValueError) as exc:
            raise RepostError(f"Não foi possível montar a arte: {exc}") from exc
        try:
            media = create_asset_from_bytes(repost.company, data, f"repost-{repost.handle}-{repost.pk}.jpg", user,
                                            category="arte", title=f"Repost de @{repost.handle}")
        except UploadError as exc:
            raise RepostError(str(exc)) from exc
    else:
        media = asset  # vídeo vai como foi postado; os créditos ficam na legenda/stickers
    with transaction.atomic():
        pub = Publication.objects.create(
            company=repost.company, social_account=repost.social_account, post_type=PostType.STORY,
            title=f"Repost de @{repost.handle}", caption=f"📸 @{repost.handle}",
            timezone=repost.company.timezone, created_by=user,
            internal_notes=f"Autorizado no direct em {timezone.localtime(repost.answered_at or timezone.now()):%d/%m %H:%M}: "
                           f"“{repost.answer or 'autorizado manualmente'}”.")
        PublicationMedia.objects.create(publication=pub, asset=media, position=0)
        pub_services.record(pub, "criada_repost", user, message=f"Repost da marcação de @{repost.handle}")
        repost.publication = pub
        repost.status = ClientRepost.CREATED
        repost.error = ""
        repost.save(update_fields=["publication", "status", "error", "updated_at"])
    try:
        pub_services.submit_for_approval(pub, user)
    except pub_services.PublicationError as exc:
        logger.info("Repost %s ficou em rascunho: %s", repost.pk, exc)
    return pub


def _notify(repost, title, message):
    from apps.notifications.services import notify_company

    try:
        notify_company(repost.company, title, message, link=reverse("reposts:list"))
    except Exception:  # noqa: BLE001
        logger.warning("Falha ao notificar repost %s", repost.pk, exc_info=True)
