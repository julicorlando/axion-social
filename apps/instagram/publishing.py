"""Publicação de conteúdo via Content Publishing API oficial do Instagram.

Fluxo: criar container(s) → aguardar status FINISHED → media_publish.
Os IDs dos containers são persistidos a cada passo, permitindo retomar
após falhas e reconciliar sem publicar em duplicidade.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from apps.media_library.services import signed_media_url
from apps.publications.models import PostType

from .client import GraphClient, MetaAPIError

logger = logging.getLogger(__name__)

CONTAINER_TTL = timedelta(hours=23)  # containers expiram em 24h
MEDIA_NOT_READY_CODES = {9007}


@dataclass
class StepResult:
    state: str  # "published" | "waiting" | "reconcile"
    retry_in: int = 0
    message: str = ""


class PublishFatalError(Exception):
    """Erro definitivo (não adianta tentar de novo sem intervenção)."""


class PublishRetryableError(Exception):
    def __init__(self, message, retry_in=None):
        super().__init__(message)
        self.retry_in = retry_in


def _media_params(asset, post_type, *, carousel_item=False):
    if asset.is_image:
        params = {"image_url": signed_media_url(asset, "publish")}
        if post_type == PostType.STORY:
            params["media_type"] = "STORIES"
        if carousel_item:
            params["is_carousel_item"] = "true"
        return params
    params = {"video_url": signed_media_url(asset, "original")}
    if post_type == PostType.STORY:
        params["media_type"] = "STORIES"
    elif carousel_item:
        params.update(media_type="VIDEO", is_carousel_item="true")
    else:
        params["media_type"] = "REELS"
    return params


def _user_tags_param(pub, asset):
    """Pessoas marcadas: imagens exigem posição (x, y); vídeos/Reels e Stories aceitam só o @."""
    tags = [t for t in (pub.user_tags or []) if t.get("username")]
    if not tags:
        return None
    if asset is not None and asset.is_image and pub.post_type != PostType.STORY:
        n = len(tags)
        out = []
        for i, t in enumerate(tags):
            x = t.get("x") if t.get("x") is not None else round(0.15 + 0.7 * ((i + 0.5) / n), 2)
            y = t.get("y") if t.get("y") is not None else 0.85
            out.append({"username": t["username"], "x": min(max(float(x), 0.01), 1.0), "y": min(max(float(y), 0.01), 1.0)})
        return out
    return [{"username": t["username"]} for t in tags]


def _apply_extras(params, pub, asset=None):
    """Collab, marcações, Reels de teste, capa por quadro e nome do áudio."""
    import json

    if pub.collaborators and pub.post_type != PostType.STORY:
        params["collaborators"] = json.dumps(list(pub.collaborators)[:3])
    if pub.post_type != PostType.CAROUSEL:
        tags = _user_tags_param(pub, asset)
        if tags:
            params["user_tags"] = json.dumps(tags)
    if pub.post_type == PostType.REELS:
        if pub.trial_strategy:
            params["trial_params"] = json.dumps({"graduation_strategy": pub.trial_strategy})
        if pub.thumb_offset_ms is not None and "cover_url" not in params:
            params["thumb_offset"] = str(pub.thumb_offset_ms)
        if pub.audio_name:
            params["audio_name"] = pub.audio_name[:100]


def check_quota(client, account):
    """Respeita o limite oficial de publicações em 24h."""
    try:
        data = client.get(f"{account.external_id}/content_publishing_limit", fields="quota_usage,config")
    except MetaAPIError as exc:
        logger.info("Não foi possível consultar a cota de publicação: %s", exc)
        return
    item = (data.get("data") or [{}])[0]
    usage = item.get("quota_usage")
    total = (item.get("config") or {}).get("quota_total")
    if usage is not None and total and usage >= total:
        raise PublishRetryableError("Limite de publicações em 24h atingido na conta.", retry_in=3600)


def create_containers(client, pub, account):
    media = pub.ordered_media()
    if not media:
        raise PublishFatalError("Publicação sem mídia.")
    caption = pub.full_caption
    if pub.post_type == PostType.CAROUSEL:
        children = list(pub.child_container_ids or [])
        for asset in media[len(children):]:
            item_params = _media_params(asset, pub.post_type, carousel_item=True)
            if not children and asset.is_image and (tags := _user_tags_param(pub, asset)):
                import json

                item_params["user_tags"] = json.dumps(tags)  # marcações vão no 1º item do carrossel
            res = client.post(f"{account.external_id}/media", **item_params)
            children.append(res["id"])
            pub.child_container_ids = children
            pub.container_created_at = pub.container_created_at or timezone.now()
            pub.save(update_fields=["child_container_ids", "container_created_at"])
        for cid in children:
            status = container_status(client, cid)
            if status == "IN_PROGRESS":
                return StepResult("waiting", 20, "Processando itens do carrossel")
            if status in ("ERROR", "EXPIRED"):
                reset_containers(pub)
                raise PublishRetryableError(f"Item do carrossel com status {status}.", retry_in=60)
        params = {"media_type": "CAROUSEL", "children": ",".join(children), "caption": caption}
        _apply_extras(params, pub)
    else:
        params = _media_params(media[0], pub.post_type)
        if pub.post_type != PostType.STORY:
            params["caption"] = caption
        if pub.post_type == PostType.IMAGE and pub.alt_text:
            params["alt_text"] = pub.alt_text[:1000]
        if pub.post_type == PostType.REELS:
            params["share_to_feed"] = "true"
            if pub.cover_asset_id and pub.cover_asset.is_image:
                params["cover_url"] = signed_media_url(pub.cover_asset, "publish")
        _apply_extras(params, pub, media[0])
    if pub.is_ai_generated:
        params["is_ai_generated"] = "true"
    res = client.post(f"{account.external_id}/media", **params)
    pub.container_id = res["id"]
    pub.container_created_at = pub.container_created_at or timezone.now()
    pub.save(update_fields=["container_id", "container_created_at"])
    return None


def container_status(client, container_id):
    data = client.get(container_id, fields="status_code,status")
    return data.get("status_code") or "IN_PROGRESS"


def reset_containers(pub):
    pub.container_id = ""
    pub.child_container_ids = []
    pub.container_created_at = None
    pub.save(update_fields=["container_id", "child_container_ids", "container_created_at"])


def run_publish_step(pub):
    """Executa o próximo passo de publicação. Idempotente e retomável."""
    account = pub.social_account
    client = GraphClient.for_account(account)

    if pub.container_created_at and timezone.now() - pub.container_created_at > CONTAINER_TTL:
        reset_containers(pub)

    if not pub.container_id:
        check_quota(client, account)
        waiting = create_containers(client, pub, account)
        if waiting:
            return waiting

    status = container_status(client, pub.container_id)
    if status == "IN_PROGRESS":
        return StepResult("waiting", 30, "Meta processando a mídia")
    if status == "EXPIRED":
        reset_containers(pub)
        return StepResult("waiting", 5, "Container expirado; recriando")
    if status == "ERROR":
        detail = client.get(pub.container_id, fields="status").get("status", "")
        reset_containers(pub)
        raise PublishFatalError(f"A Meta rejeitou a mídia: {detail or 'erro no processamento'}.")
    if status == "PUBLISHED":
        return StepResult("reconcile", 0, "Container já publicado; reconciliando")

    # FINISHED → publicar. Marca o pedido ANTES da chamada (para reconciliação).
    pub.publish_requested_at = timezone.now()
    pub.save(update_fields=["publish_requested_at"])
    try:
        res = client.post(f"{account.external_id}/media_publish", creation_id=pub.container_id)
    except MetaAPIError as exc:
        if exc.code in MEDIA_NOT_READY_CODES:
            return StepResult("waiting", 30, "Mídia ainda não pronta")
        raise
    finalize_published(client, pub, res["id"])
    return StepResult("published")


def finalize_published(client, pub, media_id):
    pub.external_id = str(media_id)
    pub.published_at = timezone.now()
    try:
        info = client.get(media_id, fields="permalink,timestamp")
        pub.permalink = info.get("permalink", "")
    except Exception as exc:  # noqa: BLE001
        logger.info("Sem permalink para %s: %s", media_id, exc)
    pub.save(update_fields=["external_id", "published_at", "permalink"])
    if not pub.comments_enabled and pub.post_type != PostType.STORY:
        try:
            client.post(str(media_id), comment_enabled="false")
        except Exception as exc:  # noqa: BLE001 — o post já foi publicado
            logger.warning("Não foi possível desativar comentários de %s: %s", pub.pk, exc)
    if pub.first_comment and pub.post_type != PostType.STORY and not pub.first_comment_id:
        try:
            res = client.post(f"{media_id}/comments", message=pub.first_comment)
            pub.first_comment_id = res.get("id", "")
            pub.save(update_fields=["first_comment_id"])
        except Exception as exc:  # noqa: BLE001 — o post já foi publicado
            logger.warning("Primeiro comentário não publicado (%s): %s", pub.pk, exc)


def reconcile(pub):
    """Verifica no Instagram se a publicação foi realizada.

    Retorna "published", "retry" (seguro tentar de novo) ou "unknown".
    """
    account = pub.social_account
    client = GraphClient.for_account(account)
    status = None
    if pub.container_id:
        try:
            status = container_status(client, pub.container_id)
        except MetaAPIError as exc:
            logger.info("Container %s inacessível: %s", pub.container_id, exc)
    if status in ("FINISHED", "IN_PROGRESS"):
        return "retry"
    if status in ("EXPIRED", "ERROR") or (status is None and not pub.publish_requested_at):
        reset_containers(pub)
        return "retry"

    since = (pub.publish_requested_at or pub.updated_at) - timedelta(minutes=5)
    media = client.get(f"{account.external_id}/media", fields="id,caption,permalink,timestamp", limit=25)
    target = (pub.full_caption or "").strip()[:200]
    from django.utils.dateparse import parse_datetime

    for item in media.get("data", []):
        ts = parse_datetime(item.get("timestamp", "").replace("+0000", "+00:00"))
        if ts and ts < since:
            continue
        if (item.get("caption") or "").strip()[:200] == target:
            finalize_published(client, pub, item["id"])
            return "published"
    if status == "PUBLISHED" and pub.post_type == PostType.STORY:
        # stories não aparecem em /media; container PUBLISHED confirma a publicação
        pub.external_id = pub.external_id or ""
        pub.published_at = timezone.now()
        pub.save(update_fields=["published_at"])
        return "published"
    return "unknown"
