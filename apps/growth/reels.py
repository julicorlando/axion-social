"""Editor simples de Reels: corte, formato 9:16 com fundo desfocado, título, legendas na tela e capa."""
import os
import subprocess
import tempfile

from PIL import Image, ImageDraw

from apps.core import emoji_text as emoji
from apps.designer import render
from apps.media_library.models import MediaAsset
from apps.media_library.services import _local_path, create_asset_from_bytes, probe_video

W, H = 1080, 1920
MAX_SECONDS = 180


class ReelError(Exception):
    pass


def _text_png(text, path, *, size=64, box=True, width=960, color="#FFFFFF", bg=(0, 0, 0, 165)):
    img = Image.new("RGBA", (W, 600), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fnt, lines = render.fit_text(d, text, "Poppins-Bold.ttf", size, int(size * 0.7), width, 3)
    lead = int(fnt.size * 1.2)
    h = lead * len(lines) + 50
    if box:
        widest = max(emoji.length(d, " ".join(w for w, _ in ln) if ln and isinstance(ln[0], tuple) else str(ln), font=fnt)
                     for ln in lines)
        d.rounded_rectangle(((W - widest) / 2 - 36, 0, (W + widest) / 2 + 36, h), radius=34, fill=bg)
    y = 25
    for ln in lines:
        txt = " ".join(w for w, _ in ln) if ln and isinstance(ln[0], tuple) else str(ln)
        emoji.text(d, (W / 2, y + lead / 2), txt, font=fnt, fill=color, anchor="mm")
        y += lead
    img.crop((0, 0, W, h + 2)).save(path)


def make_reel(asset: MediaAsset, user, *, start=0.0, end=None, title="", subtitles=(), cover_at=None,
              cover_title=True):
    """Gera um novo vídeo 1080x1920 e uma capa; devolve (video_asset, cover_asset)."""
    if not asset.is_video:
        raise ReelError("Escolha um vídeo da biblioteca.")
    src, is_tmp = _local_path(asset.file)
    try:
        meta = probe_video(src)
        duration = meta["duration"] or 0
        start = max(0.0, float(start or 0))
        end = min(float(end or duration), duration) if duration else float(end or start + 30)
        if end - start < 3:
            raise ReelError("O trecho precisa ter pelo menos 3 segundos.")
        if end - start > MAX_SECONDS:
            raise ReelError(f"O trecho pode ter no máximo {MAX_SECONDS} segundos.")
        with tempfile.TemporaryDirectory() as tmp:
            inputs, filters, last = ["-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", src], [], "v0"
            filters.append("[0:v]split[a][b];"
                           f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                           "scale=270:480,boxblur=10:2,scale=1080:1920[bg];"
                           f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
                           "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30[v0]")
            idx = 1
            if title.strip():
                p = os.path.join(tmp, "title.png")
                _text_png(title.strip(), p, size=72)
                inputs += ["-i", p]
                filters.append(f"[{last}][{idx}:v]overlay=(W-w)/2:170[v{idx}]")
                last, idx = f"v{idx}", idx + 1
            for t0, t1, text in subtitles:
                if not str(text).strip():
                    continue
                p = os.path.join(tmp, f"sub{idx}.png")
                _text_png(str(text).strip(), p, size=56, bg=(0, 0, 0, 185))
                inputs += ["-i", p]
                a, b = max(0.0, float(t0)), max(0.0, float(t1))
                filters.append(f"[{last}][{idx}:v]overlay=(W-w)/2:H-h-330:enable='between(t,{a:.2f},{b:.2f})'"
                               f"[v{idx}]")
                last, idx = f"v{idx}", idx + 1
            out = os.path.join(tmp, "reel.mp4")
            cmd = ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(filters), "-map", f"[{last}]", "-map", "0:a?",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart", out]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=900, check=False)
            if res.returncode != 0 or not os.path.exists(out):
                raise ReelError("Não foi possível processar o vídeo: " + (res.stderr or "")[-300:])
            cover_path = os.path.join(tmp, "cover.jpg")
            at = min(max(0.0, float(cover_at if cover_at not in (None, "") else 0.5)), end - start - 0.1)
            subprocess.run(["ffmpeg", "-y", "-ss", f"{at:.2f}", "-i", out, "-frames:v", "1", "-q:v", "2", cover_path],
                           capture_output=True, timeout=120, check=False)
            with open(out, "rb") as fh:
                video_bytes = fh.read()
            cover_bytes = None
            if os.path.exists(cover_path):
                if cover_title and title.strip():
                    with Image.open(cover_path) as im:
                        im = im.convert("RGBA")
                        tp = os.path.join(tmp, "ctitle.png")
                        _text_png(title.strip(), tp, size=92, bg=(0, 0, 0, 175))
                        with Image.open(tp) as t:
                            im.alpha_composite(t, ((W - t.width) // 2, (H - t.height) // 2))
                        im.convert("RGB").save(cover_path, "JPEG", quality=92)
                with open(cover_path, "rb") as fh:
                    cover_bytes = fh.read()
    finally:
        if is_tmp:
            os.unlink(src)
    base = os.path.splitext(asset.original_name)[0][:60]
    video = create_asset_from_bytes(asset.company, video_bytes, f"reels-{base}.mp4", user, category="geral",
                                    title=(title or base)[:150])
    cover = create_asset_from_bytes(asset.company, cover_bytes, f"capa-{base}.jpg", user, category="arte",
                                    title=f"Capa · {title or base}"[:150]) if cover_bytes else None
    return video, cover
