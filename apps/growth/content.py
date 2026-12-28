"""Criação de publicações com arte automática (planejamento com IA, campanhas e integrações de agenda)."""
import io
import logging
import re

from django.db import transaction
from PIL import Image, ImageDraw

from apps.core import emoji_text as emoji
from apps.designer import render
from apps.media_library.services import create_asset_from_bytes
from apps.publications import services as pub_services
from apps.publications.models import PostType, Publication, PublicationStatus
from apps.social_accounts.models import SocialAccount

logger = logging.getLogger(__name__)


def company_logo(company):
    """Logotipo da empresa (arquivo de identidade visual) ou um selo com o nome."""
    if company.logo:
        try:
            company.logo.open("rb")
            with Image.open(company.logo) as im:
                logo = im.convert("RGBA")
                logo.load()
            company.logo.close()
            bg = Image.new("RGB", logo.size, "white")
            bg.paste(logo, mask=logo.getchannel("A"))
            return bg
        except (OSError, ValueError):
            logger.info("Logotipo da empresa %s ilegível; usando o nome.", company.pk)
    name = company.trade_name[:16]
    img = Image.new("RGB", (420, 320), "white")
    d = ImageDraw.Draw(img)
    fnt = render.font("Poppins-Bold.ttf", 70)
    while emoji.length(d, name, font=fnt) > 400 and fnt.size > 24:
        fnt = render.font("Poppins-Bold.ttf", fnt.size - 4)
    emoji.text(d, (210, 160), name, font=fnt, fill=company.primary_color or "#1E2A78", anchor="mm")
    return img


def brand_defaults(company):
    """Textos padrão das artes vindos da própria empresa (nunca de uma marca fixa)."""
    handle = (SocialAccount.objects.filter(company=company, status=SocialAccount.STATUS_CONNECTED)
              .values_list("username", flat=True).first())
    site = re.sub(r"^https?://(www\.)?", "", company.website or "").rstrip("/")
    contato = " · ".join(x for x in ("@" + handle if handle else "", site) if x)
    return {"cta": "Fale com a gente", "cta_detalhe": contato or company.trade_name,
            "rodape": site or ("@" + handle if handle else company.trade_name)}


def render_art(company, post_type, spec, niche="geral", photo=None, index=1, total=1):
    theme = render.THEMES.get(niche, render.THEMES["geral"])
    spec = {**brand_defaults(company), **{k: v for k, v in spec.items() if v}}
    logo = company_logo(company)
    if post_type == PostType.STORY:
        return render.render_story(photo, logo, spec, theme)
    return render.render_feed(photo, logo, spec, theme, index, total)


@transaction.atomic
def create_post(company, user, *, title, post_type, slides, caption="", hashtags="", scheduled_at=None,
                niche="geral", submit=True, photo=None, source="automatico"):
    """Cria a publicação, gera as artes e (opcionalmente) envia para aprovação.

    ``slides``: lista de specs do renderizador (titulo, destaque, texto, cta, cta_detalhe, tag, visual).
    """
    account = SocialAccount.objects.filter(company=company, status=SocialAccount.STATUS_CONNECTED).first()
    if post_type == PostType.CAROUSEL and len(slides) < 2:
        post_type = PostType.IMAGE
    if post_type != PostType.CAROUSEL:
        slides = slides[:1]
    pub = Publication.objects.create(
        company=company, social_account=account, title=title[:150], caption=caption[:2000], hashtags=hashtags,
        post_type=post_type, scheduled_at=scheduled_at, timezone=company.timezone, created_by=user,
        status=PublicationStatus.RASCUNHO)
    assets = []
    for i, spec in enumerate(slides, start=1):
        data = render_art(company, post_type, spec, niche, photo if i == 1 else None, i, len(slides))
        assets.append(create_asset_from_bytes(company, data, f"auto-{pub.pk}-{i}.jpg", user, category="arte",
                                              title=spec.get("titulo", "")[:150]))
    pub_services.set_media(pub, [a.pk for a in assets])
    pub_services.record(pub, "criada_automaticamente", user, message=source)
    if submit:
        try:
            pub_services.submit_for_approval(pub, user)
        except pub_services.PublicationError as exc:
            logger.info("Publicação %s ficou como rascunho: %s", pub.pk, exc)
    return pub


def photo_from_bytes(data: bytes):
    try:
        im = Image.open(io.BytesIO(data))
        return im.convert("RGB")
    except OSError:
        return None
