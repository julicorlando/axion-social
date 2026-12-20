"""Processamento de arquivos enviados para a biblioteca de mídias."""

import io
import json
import logging
import mimetypes
import os
import shutil
import subprocess
import tempfile

from django.conf import settings
from django.core import signing
from django.core.files.base import ContentFile
from django.urls import reverse
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import MediaAsset

logger = logging.getLogger(__name__)

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic"}
VIDEO_EXT = {".mp4", ".mov", ".m4v"}
DOC_EXT = {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".txt", ".ai", ".psd", ".svg", ".zip"}
FONT_EXT = {".ttf", ".otf", ".woff", ".woff2"}
MAX_UPLOAD = {"IMAGEM": 30 * 1024 * 1024, "VIDEO": 500 * 1024 * 1024, "DOCUMENTO": 100 * 1024 * 1024,
              "FONTE": 10 * 1024 * 1024}
SIGN_SALT = "axion.media.signed-url"

Image.MAX_IMAGE_PIXELS = 80_000_000


class UploadError(Exception):
    pass


def detect_kind(name):
    ext = os.path.splitext(name)[1].lower()
    if ext in IMAGE_EXT:
        return MediaAsset.KIND_IMAGE
    if ext in VIDEO_EXT:
        return MediaAsset.KIND_VIDEO
    if ext in FONT_EXT:
        return MediaAsset.KIND_FONT
    if ext in DOC_EXT:
        return MediaAsset.KIND_DOCUMENT
    raise UploadError(f"Formato de arquivo não permitido: {ext or 'sem extensão'}.")


def create_asset(company, uploaded_file, user, folder=None, category="geral", title=""):
    kind = detect_kind(uploaded_file.name)
    if uploaded_file.size > MAX_UPLOAD[kind]:
        raise UploadError(f"Arquivo muito grande ({uploaded_file.size // (1024 * 1024)} MB).")
    used = MediaAsset.storage_used(company)
    if used + uploaded_file.size > company.storage_limit_bytes:
        raise UploadError("Limite de armazenamento do plano atingido. Esvazie a lixeira ou faça upgrade.")
    if kind == MediaAsset.KIND_IMAGE:
        _validate_image(uploaded_file)
    asset = MediaAsset(company=company, original_name=os.path.basename(uploaded_file.name)[:255], kind=kind,
                       uploaded_by=user, folder=folder, category=category, title=title,
                       size_bytes=uploaded_file.size,
                       mime_type=mimetypes.guess_type(uploaded_file.name)[0] or "application/octet-stream")
    asset.file.save(uploaded_file.name, uploaded_file, save=False)
    asset.save()
    try:
        if kind == MediaAsset.KIND_IMAGE:
            process_image(asset)
        elif kind == MediaAsset.KIND_VIDEO:
            process_video(asset)
    except Exception:  # noqa: BLE001 — o upload continua válido mesmo sem derivados
        logger.exception("Falha ao processar mídia %s", asset.pk)
    return asset


def create_asset_from_bytes(company, data: bytes, filename, user, category="arte", title=""):
    return create_asset(company, ContentFile(data, name=filename), user, category=category, title=title)


def _validate_image(f):
    try:
        pos = f.tell() if hasattr(f, "tell") else 0
        with Image.open(f) as im:
            im.verify()
        f.seek(pos)
    except (UnidentifiedImageError, OSError) as exc:
        raise UploadError("O arquivo não é uma imagem válida.") from exc


def process_image(asset):
    asset.file.open("rb")
    with Image.open(asset.file) as im:
        im = ImageOps.exif_transpose(im)
        asset.width, asset.height = im.size
        rgb = im.convert("RGB") if im.mode not in ("RGB",) else im
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            rgb = bg
        # Versão JPEG para publicação (o Instagram aceita apenas JPEG via API)
        pub = rgb
        if max(pub.size) > 1440:
            pub = pub.copy()
            pub.thumbnail((1440, 1440 * 2))
        buf = io.BytesIO()
        pub.save(buf, "JPEG", quality=92, optimize=False)
        if buf.tell() > 8 * 1024 * 1024:
            buf = io.BytesIO()
            pub.save(buf, "JPEG", quality=80)
        asset.publish_file.save("publicar.jpg", ContentFile(buf.getvalue()), save=False)
        thumb = rgb.copy()
        thumb.thumbnail((480, 480))
        tbuf = io.BytesIO()
        thumb.save(tbuf, "JPEG", quality=80)
        asset.thumbnail.save("thumb.jpg", ContentFile(tbuf.getvalue()), save=False)
    asset.file.close()
    asset.save()


def _local_path(field):
    """Retorna um caminho local (copia para tmp se o storage for remoto)."""
    try:
        return field.path, False
    except NotImplementedError:
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(field.name)[1])
        with field.open("rb") as src:
            shutil.copyfileobj(src, tmp)
        tmp.close()
        return tmp.name, True


def probe_video(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path],
                         capture_output=True, text=True, timeout=60, check=True)
    info = json.loads(out.stdout)
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "duration": float(info.get("format", {}).get("duration") or 0),
        "width": video.get("width"),
        "height": video.get("height"),
        "codec": video.get("codec_name", ""),
    }


def process_video(asset):
    path, is_tmp = _local_path(asset.file)
    try:
        meta = probe_video(path)
        asset.duration_seconds = meta["duration"]
        asset.width, asset.height = meta["width"], meta["height"]
        asset.video_codec = meta["codec"]
        with tempfile.TemporaryDirectory() as tmpd:
            thumb = os.path.join(tmpd, "thumb.jpg")
            subprocess.run(["ffmpeg", "-y", "-ss", "1", "-i", path, "-frames:v", "1", "-vf", "scale=480:-2", thumb],
                           capture_output=True, timeout=120, check=False)
            if os.path.exists(thumb):
                with open(thumb, "rb") as fh:
                    asset.thumbnail.save("thumb.jpg", ContentFile(fh.read()), save=False)
        asset.save()
    finally:
        if is_tmp:
            os.unlink(path)


# URLs assinadas e temporárias -------------------------------------------------

def signed_media_url(asset, variant="publish"):
    """URL HTTPS temporária para a Meta baixar a mídia. Não expõe a biblioteca."""
    token = signing.dumps({"a": str(asset.uuid), "v": variant}, salt=SIGN_SALT, compress=True)
    return settings.SITE_URL + reverse("media_library:signed", args=[token])


def resolve_signed_token(token):
    data = signing.loads(token, salt=SIGN_SALT, max_age=settings.SIGNED_MEDIA_URL_MAX_AGE)
    asset = MediaAsset.objects.filter(uuid=data["a"], deleted_at__isnull=True).first()
    return asset, data.get("v", "publish")


MAX_URL_IMPORT = 30 * 1024 * 1024


def _public_host(host):
    """Recusa endereços internos (evita que o servidor busque a própria rede)."""
    import ipaddress
    import socket
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UploadError("Não foi possível encontrar esse endereço.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise UploadError("Endereço não permitido.")


def fetch_url(url):
    """Baixa um arquivo público por HTTPS (até 30 MB, sem seguir para redes internas)."""
    from urllib.parse import urlparse

    import httpx

    for _ in range(4):
        parts = urlparse(url)
        if parts.scheme != "https" or not parts.hostname:
            raise UploadError("Use um link https://.")
        _public_host(parts.hostname)
        try:
            with httpx.stream("GET", url, timeout=20, follow_redirects=False,
                              headers={"User-Agent": "AxionSocial/1.0"}) as resp:
                if resp.is_redirect:
                    url = str(resp.next_request.url) if resp.next_request else ""
                    continue
                if resp.status_code != 200:
                    raise UploadError(f"O link respondeu HTTP {resp.status_code}.")
                data = bytearray()
                for chunk in resp.iter_bytes():
                    data += chunk
                    if len(data) > MAX_URL_IMPORT:
                        raise UploadError("Arquivo muito grande (máx. 30 MB por link).")
                return bytes(data)
        except httpx.HTTPError as exc:
            raise UploadError("Não foi possível baixar o arquivo do link.") from exc
    raise UploadError("Redirecionamentos demais.")


def create_asset_from_url(company, url, user, folder=None, category="geral"):
    from urllib.parse import unquote, urlparse

    name = os.path.basename(unquote(urlparse(url).path)) or "arquivo"
    detect_kind(name)  # valida a extensão antes de baixar
    data = fetch_url(url)
    return create_asset(company, ContentFile(data, name=name), user, folder=folder, category=category)
