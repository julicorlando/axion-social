"""Regras de validação de publicações conforme limites da API do Instagram."""

import re

from .models import PostType

MAX_CAPTION = 2200
MAX_HASHTAGS = 30
MAX_MENTIONS = 20
IMAGE_MAX_BYTES = 8 * 1024 * 1024
VIDEO_MAX_BYTES = 300 * 1024 * 1024
FEED_MIN_RATIO, FEED_MAX_RATIO = 4 / 5, 1.91
REELS_MIN_SECONDS, REELS_MAX_SECONDS = 3, 15 * 60
STORY_VIDEO_MAX_SECONDS = 60
CAROUSEL_VIDEO_MAX_SECONDS = 60
CAROUSEL_MIN, CAROUSEL_MAX = 2, 10

HASHTAG_RE = re.compile(r"(?<!\w)#\w+", re.UNICODE)
MENTION_RE = re.compile(r"(?<!\w)@[\w.]+", re.UNICODE)


def caption_stats(text):
    return {
        "chars": len(text),
        "hashtags": len(HASHTAG_RE.findall(text)),
        "mentions": len(MENTION_RE.findall(text)),
    }


USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
MAX_COLLABORATORS = 3
MAX_USER_TAGS = 20


def validate_extras(pub):
    """Collab, pessoas marcadas, Reels de teste, capa e áudio: regras da Content Publishing API."""
    errors, t = [], pub.post_type
    collabs = pub.collaborators or []
    if collabs:
        if t == PostType.STORY:
            errors.append("Collab (coautoria) não está disponível para Stories.")
        if len(collabs) > MAX_COLLABORATORS:
            errors.append(f"No máximo {MAX_COLLABORATORS} colaboradores por publicação.")
        bad = [c for c in collabs if not USERNAME_RE.match(str(c))]
        if bad:
            errors.append(f"Usuário inválido no collab: {', '.join(map(str, bad))}.")
    tags = pub.user_tags or []
    if tags:
        if len(tags) > MAX_USER_TAGS:
            errors.append(f"No máximo {MAX_USER_TAGS} pessoas marcadas.")
        bad = [str(x.get("username")) for x in tags if not USERNAME_RE.match(str(x.get("username", "")))]
        if bad:
            errors.append(f"Usuário inválido nas marcações: {', '.join(bad)}.")
    if pub.trial_strategy and t != PostType.REELS:
        errors.append("Reels de teste só vale para publicações do tipo Reels.")
    if pub.audio_name and t != PostType.REELS:
        errors.append("O nome do áudio só vale para Reels.")
    if pub.thumb_offset_ms is not None and t != PostType.REELS:
        errors.append("O quadro da capa só vale para Reels.")
    return errors


def validate_publication(pub, media=None, *, for_publish=False):
    """Retorna lista de erros (strings). Lista vazia = válida."""
    errors = []
    media = media if media is not None else pub.ordered_media()
    stats = caption_stats(pub.full_caption)
    if stats["chars"] > MAX_CAPTION:
        errors.append(f"A legenda (com hashtags) tem {stats['chars']} caracteres; o limite é {MAX_CAPTION}.")
    if stats["hashtags"] > MAX_HASHTAGS:
        errors.append(f"Máximo de {MAX_HASHTAGS} hashtags por publicação ({stats['hashtags']} encontradas).")
    if stats["mentions"] > MAX_MENTIONS:
        errors.append(f"Máximo de {MAX_MENTIONS} menções por publicação.")

    t = pub.post_type
    errors += validate_extras(pub)
    images = [m for m in media if m.is_image]
    videos = [m for m in media if m.is_video]
    others = [m for m in media if not (m.is_image or m.is_video)]
    if others:
        errors.append("Somente imagens e vídeos podem ser publicados.")

    if for_publish or media:
        if t == PostType.IMAGE:
            if len(media) != 1 or len(images) != 1:
                errors.append("Publicação de imagem exige exatamente 1 imagem.")
        elif t == PostType.CAROUSEL:
            if not CAROUSEL_MIN <= len(media) <= CAROUSEL_MAX:
                errors.append(f"Carrossel exige de {CAROUSEL_MIN} a {CAROUSEL_MAX} itens.")
        elif t == PostType.REELS:
            if len(media) != 1 or len(videos) != 1:
                errors.append("Reels exige exatamente 1 vídeo.")
        elif t == PostType.STORY:
            if len(media) != 1:
                errors.append("Story exige exatamente 1 imagem ou vídeo.")

    for m in media:
        name = str(m)
        if m.is_image:
            ratio = m.aspect_ratio
            in_feed = t in (PostType.IMAGE, PostType.CAROUSEL)
            if in_feed and ratio and not (FEED_MIN_RATIO - 0.01 <= ratio <= FEED_MAX_RATIO + 0.01):
                errors.append(f"{name}: proporção {ratio:.2f} fora do permitido no feed (4:5 a 1,91:1).")
            size = m.publish_file.size if m.publish_file else m.size_bytes
            if size > IMAGE_MAX_BYTES:
                errors.append(f"{name}: imagem acima de 8 MB.")
        elif m.is_video:
            d = m.duration_seconds
            if m.size_bytes > VIDEO_MAX_BYTES:
                errors.append(f"{name}: vídeo acima de 300 MB.")
            if d is None:
                if for_publish:
                    errors.append(f"{name}: não foi possível ler a duração do vídeo.")
                continue
            if t == PostType.REELS and not REELS_MIN_SECONDS <= d <= REELS_MAX_SECONDS:
                errors.append(f"{name}: Reels deve ter entre 3 segundos e 15 minutos.")
            if t == PostType.STORY and d > STORY_VIDEO_MAX_SECONDS:
                errors.append(f"{name}: vídeo de Story deve ter até 60 segundos.")
            if t == PostType.CAROUSEL and d > CAROUSEL_VIDEO_MAX_SECONDS:
                errors.append(f"{name}: vídeos em carrossel devem ter até 60 segundos.")
            if m.video_codec and m.video_codec not in ("h264", "hevc"):
                errors.append(f"{name}: codec {m.video_codec} não suportado (use H.264 ou HEVC).")

    if for_publish:
        acc = pub.social_account
        if acc is None:
            errors.append("Selecione a conta social de destino.")
        elif not acc.is_usable:
            errors.append(f"A conta @{acc.username} não está conectada.")
        elif acc.company_id != pub.company_id:
            errors.append("Conta social de outra empresa.")
    return errors
