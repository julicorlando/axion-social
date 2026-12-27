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


# Importação por link --------------------------------------------------------------

URL_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif",
             "video/mp4": ".mp4", "video/quicktime": ".mov"}


def _public_host(host):
    """True só se todos os endereços do host forem públicos (evita acessar a rede interna do servidor)."""
    import ipaddress
    import socket

    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        return False
    addrs = {ipaddress.ip_address(i[4][0]) for i in infos}
    return bool(addrs) and all(a.is_global and not a.is_multicast for a in addrs)


def import_from_url(company, url, user, folder=None, category="geral", max_redirects=3):
    """Baixa uma imagem ou vídeo de um link https e salva na biblioteca da empresa."""
    from urllib.parse import unquote, urljoin, urlsplit

    import httpx

    url = (url or "").strip()
    for _ in range(max_redirects + 1):
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise UploadError("Use um link https:// de uma imagem ou vídeo.")
        if parts.username or parts.password or (parts.port not in (None, 443)):
            raise UploadError("Link não permitido.")
        if not _public_host(parts.hostname):
            raise UploadError("Esse endereço não pode ser acessado.")
        try:
            with httpx.stream("GET", url, follow_redirects=False, timeout=httpx.Timeout(10, read=60),
                              headers={"User-Agent": "AxionSocial/1.0 (+importacao de midia)"}) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                if r.status_code != 200:
                    raise UploadError(f"O link respondeu com erro {r.status_code}.")
                ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                ext = URL_TYPES.get(ctype)
                name = unquote(os.path.basename(parts.path)) or "importado"
                if ext is None:
                    ext = os.path.splitext(name)[1].lower()
                    if ext not in IMAGE_EXT | VIDEO_EXT or ctype not in ("application/octet-stream", "binary/octet-stream"):
                        raise UploadError("O link não é de uma imagem (JPG, PNG, WebP, GIF) ou vídeo (MP4, MOV).")
                kind = MediaAsset.KIND_VIDEO if ext in VIDEO_EXT else MediaAsset.KIND_IMAGE
                limit = MAX_UPLOAD[kind]
                if int(r.headers.get("content-length") or 0) > limit:
                    raise UploadError("Arquivo muito grande.")
                buf = io.BytesIO()
                for chunk in r.iter_bytes(1 << 16):
                    buf.write(chunk)
                    if buf.tell() > limit:
                        raise UploadError("Arquivo muito grande.")
        except httpx.HTTPError as exc:
            raise UploadError("Não foi possível baixar o arquivo desse link.") from exc
        base = os.path.splitext(name)[0][:80] or "importado"
        return create_asset(company, ContentFile(buf.getvalue(), name=base + ext), user, folder=folder,
                            category=category)
    raise UploadError("O link redireciona vezes demais.")
