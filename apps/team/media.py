"""Produção de mídia do time: voz, trilha, Reels animado (Motion), editor automático e carrossel."""
import asyncio
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path

import httpx
from django.conf import settings
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from apps.core import emoji_text as emoji
from apps.media_library.services import _local_path, create_asset_from_bytes, probe_video

logger = logging.getLogger(__name__)
FONTS = os.path.join(settings.BASE_DIR, "apps", "designer", "fonts")
W, H = 1080, 1920
CW, CH = 1080, 1350  # carrossel 4:5


class MediaError(Exception):
    pass


def _font(size, bold=True):
    return ImageFont.truetype(os.path.join(FONTS, "Poppins-Bold.ttf" if bold else "Poppins-Medium.ttf"), size)


def _rgb(hexcolor, default=(124, 58, 237)):
    h = (hexcolor or "").lstrip("#")
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, IndexError):
        return default


def _wrap(draw, text, font, max_w):
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if emoji.length(draw, test, font) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _fit(draw, text, max_w, max_h, start, minimum, bold=True, lead=1.15):
    size = start
    while size >= minimum:
        f = _font(size, bold)
        lines = _wrap(draw, text, f, max_w)
        if len(lines) * size * lead <= max_h:
            return f, lines
        size -= 4
    f = _font(minimum, bold)
    return f, _wrap(draw, text, f, max_w)


def _run(cmd, timeout=900):
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if res.returncode != 0:
        raise MediaError("Falha ao processar mídia: " + (res.stderr or "")[-400:])
    return res


def _duration(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=60, check=False).stdout.strip()
        return float(out)
    except (ValueError, subprocess.SubprocessError):
        return 0.0


def _openai_config(company):
    from apps.artificial_intelligence.services import get_providers

    return next((p for p in get_providers(company) if p.provider == "openai" and p.api_key), None)


# Voz e trilha ----------------------------------------------------------------

def speak(company, text, path):
    """Narração em português: OpenAI se configurada; senão voz do próprio servidor (Piper); por último edge-tts."""
    text = (text or "").strip()
    if not text:
        return None
    cfg = _openai_config(company)
    if cfg:
        base = (cfg.base_url or "https://api.openai.com").rstrip("/")
        try:
            r = httpx.post(f"{base}/v1/audio/speech", timeout=60, headers={"Authorization": f"Bearer {cfg.api_key}"},
                           json={"model": settings.TEAM_TTS_MODEL, "voice": settings.TEAM_TTS_OPENAI_VOICE,
                                 "input": text[:3000], "response_format": "mp3"})
            if r.status_code == 200 and r.content:
                with open(path, "wb") as fh:
                    fh.write(r.content)
                return _duration(path) or None
        except httpx.HTTPError as exc:
            logger.info("TTS OpenAI falhou: %s", exc)
    from . import local_ai

    wav = f"{path}.local.wav"
    if local_ai.speak(text, wav):
        try:
            _run(["ffmpeg", "-y", "-i", wav, "-ar", "44100", "-ac", "2", path], timeout=120)
            return _duration(path) or None
        except MediaError as exc:
            logger.info("Conversão da voz local falhou: %s", exc)
        finally:
            Path(wav).unlink(missing_ok=True)
    try:
        import edge_tts

        asyncio.run(edge_tts.Communicate(text[:3000], settings.TEAM_TTS_VOICE).save(path))
        return _duration(path) or None
    except Exception as exc:  # noqa: BLE001 — voz é opcional
        logger.info("TTS edge falhou: %s", exc)
        return None


def music(path, seconds):
    """Trilha leve e original (acordes suaves + pulso), gerada na hora: sem direitos autorais."""
    chords = [(261.63, 329.63, 392.0), (196.0, 246.94, 293.66), (220.0, 261.63, 329.63), (174.61, 220.0, 261.63)]
    parts = []
    for i, (a, b, c) in enumerate(chords):
        parts.append(f"between(mod(t,8),{i * 2},{i * 2 + 2})*(sin(2*PI*{a}*t)+sin(2*PI*{b}*t)+0.8*sin(2*PI*{c}*t))")
    pad = "0.05*(" + "+".join(parts) + ")"
    pulse = "0.06*sin(2*PI*55*t)*exp(-12*mod(t,0.5))"
    expr = f"{pad}+{pulse}"
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=44100:d={seconds:.2f}",
          "-af", f"lowpass=f=2400,afade=t=in:d=1.5,afade=t=out:st={max(0.0, seconds - 2):.2f}:d=2,volume=0.9",
          "-ac", "2", path], timeout=120)
    return path


def transcribe(company, audio_path):
    """Palavras com tempo [(início, fim, palavra)]: Whisper da OpenAI se configurada; senão Whisper no servidor."""
    cfg = _openai_config(company)
    if not cfg:
        from . import local_ai

        return local_ai.transcribe(audio_path)
    base = (cfg.base_url or "https://api.openai.com").rstrip("/")
    try:
        with open(audio_path, "rb") as fh:
            r = httpx.post(f"{base}/v1/audio/transcriptions", timeout=180,
                           headers={"Authorization": f"Bearer {cfg.api_key}"},
                           data={"model": "whisper-1", "language": "pt", "response_format": "verbose_json",
                                 "timestamp_granularities[]": "word"},
                           files={"file": ("audio.mp3", fh, "audio/mpeg")})
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.info("Transcrição falhou: %s", exc)
        return None
    words = [(float(w["start"]), float(w["end"]), w["word"].strip()) for w in data.get("words", []) if w.get("word")]
    if not words:
        for s in data.get("segments", []):
            toks = s.get("text", "").split()
            if toks:
                step = (float(s["end"]) - float(s["start"])) / len(toks)
                words += [(float(s["start"]) + i * step, float(s["start"]) + (i + 1) * step, t)
                          for i, t in enumerate(toks)]
    return words


# Legendas ASS ------------------------------------------------------------------

def _ts(sec):
    sec = max(0.0, sec)
    return f"{int(sec // 3600)}:{int(sec % 3600 // 60):02d}:{sec % 60:05.2f}"


def _ass_text(t):
    return re.sub(r"[{}\\]", "", emoji.without_emoji(t)).replace("\n", "\\N")


STYLE_FORMAT = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding")


def ass_file(path, captions, hook=None, accent="#FACC15"):
    a = _rgb(accent)
    accent_ass = f"&H00{a[2]:02X}{a[1]:02X}{a[0]:02X}"
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
{STYLE_FORMAT}
Style: Cap,Poppins,82,&H00FFFFFF,{accent_ass},&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,7,2,2,70,70,430,1
Style: Hook,Poppins,86,&H00FFFFFF,&H00FFFFFF,&H00000000,&HB4000000,-1,0,0,0,100,100,0,0,3,22,0,8,80,80,250,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    if hook:
        lines.append(f"Dialogue: 1,{_ts(0.1)},{_ts(3.2)},Hook,,0,0,0,,{{\\fad(200,250)}}{_ass_text(hook.upper())}")
    for start, end, text in captions:
        lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{{\\fad(60,60)}}{_ass_text(text.upper())}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(head + "\n".join(lines) + "\n")
    return path


def group_words(words, max_words=4, max_len=1.8):
    caps, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or w[1] - cur[0][0] > max_len or re.search(r"[.!?]$", cur[-1][2])):
            caps.append((cur[0][0], cur[-1][1], " ".join(x[2] for x in cur)))
            cur = []
        cur.append(w)
    if cur:
        caps.append((cur[0][0], cur[-1][1], " ".join(x[2] for x in cur)))
    return caps


# Motion: Reels animado com narração ---------------------------------------------

def _scene_images(company, scenes, tmp, cta):
    primary, dark, accent = _rgb(company.primary_color), _rgb(company.dark_color, (15, 23, 42)), \
        _rgb(company.accent_color, (16, 185, 129))
    logo = None
    if company.logo:
        try:
            with company.logo.open("rb") as fh:
                logo = Image.open(fh).convert("RGBA")
                logo.thumbnail((360, 200))
        except Exception:  # noqa: BLE001
            logo = None
    out = []
    n = len(scenes)
    for i, sc in enumerate(scenes):
        bg = Image.new("RGB", (W, H), dark)
        grad = Image.linear_gradient("L").resize((W, H)).rotate(180 if i % 2 else 0)
        bg = Image.composite(Image.new("RGB", (W, H), primary), bg, grad.point(lambda v: int(v * 0.75)))
        deco = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dd = ImageDraw.Draw(deco)
        cx, cy = (W * (0.2 if i % 2 else 0.85), H * (0.25 + 0.1 * (i % 3)))
        dd.ellipse((cx - 420, cy - 420, cx + 420, cy + 420), fill=accent + (60,))
        dd.ellipse((W * 0.6 - 260, H * 0.82 - 260, W * 0.6 + 260, H * 0.82 + 260), fill=(255, 255, 255, 22))
        bg = Image.alpha_composite(bg.convert("RGBA"), deco.filter(ImageFilter.GaussianBlur(60)))
        d = ImageDraw.Draw(bg)
        if logo:
            bg.alpha_composite(logo, ((W - logo.width) // 2, 140))
        else:
            f = _font(40)
            emoji.text(d, (W / 2, 200), company.trade_name, font=f, fill=(255, 255, 255, 230), anchor="mm")
        # progresso
        seg = (W - 200) / n
        for k in range(n):
            col = (255, 255, 255, 235) if k <= i else (255, 255, 255, 70)
            d.rounded_rectangle((100 + k * seg + 6, H - 150, 100 + (k + 1) * seg - 6, H - 138), radius=6, fill=col)
        if i == n - 1 and cta:
            f = _font(44, bold=False)
            emoji.text(d, (W / 2, H - 260), cta, font=f, fill=(255, 255, 255, 235), anchor="mm")
        bg_path = os.path.join(tmp, f"bg{i}.png")
        bg.convert("RGB").save(bg_path)
        # texto (camada animada)
        txt = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        td = ImageDraw.Draw(txt)
        f, lines = _fit(td, sc.get("tela") or sc.get("narracao") or "", W - 180, 760, 118, 64)
        lead = int(f.size * 1.15)
        y = (H - lead * len(lines)) // 2 - 40
        for ln in lines:
            emoji.text(td, (W / 2 + 4, y + 6), ln, font=f, fill=(0, 0, 0, 90), anchor="ma", silhouette=True)
            emoji.text(td, (W / 2, y), ln, font=f, fill=(255, 255, 255, 255), anchor="ma")
            y += lead
        td.rounded_rectangle((W / 2 - 90, y + 24, W / 2 + 90, y + 40), radius=8, fill=accent + (255,))
        txt_path = os.path.join(tmp, f"tx{i}.png")
        txt.save(txt_path)
        out.append((bg_path, txt_path))
    return out


def render_motion(campaign, user, narrate=True, with_music=True):
    """Reels 1080x1920: cada cena com fundo da marca, texto animado e narração. Devolve (vídeo, capa)."""
    company = campaign.company
    scenes = (campaign.texts or {}).get("roteiro") or []
    if not scenes:
        raise MediaError("O Copywriter ainda não escreveu o roteiro.")
    cta = company.whatsapp and f"WhatsApp {company.whatsapp}" or (company.website or "")
    with tempfile.TemporaryDirectory() as tmp:
        imgs = _scene_images(company, scenes, tmp, cta)
        durs, voices = [], []
        for i, sc in enumerate(scenes):
            vp = os.path.join(tmp, f"v{i}.mp3")
            dur = speak(company, sc.get("narracao") or sc.get("tela"), vp) if narrate else None
            words = len((sc.get("narracao") or sc.get("tela") or "").split())
            durs.append(round(max(3.0 if i == 0 else 2.6, (dur or words * 0.42) + 0.5), 2))
            voices.append(vp if dur else None)
        inputs, filters, vlabels, alabels = [], [], [], []
        for i, ((bgp, txp), d) in enumerate(zip(imgs, durs, strict=True)):
            frames = int(d * 30)
            inputs += ["-loop", "1", "-t", f"{d}", "-i", bgp, "-loop", "1", "-t", f"{d}", "-i", txp]
            b, t = 2 * i, 2 * i + 1
            filters.append(f"[{b}:v]zoompan=z='1+0.05*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                           f":d={frames}:s={W}x{H}:fps=30,setsar=1[z{i}]")
            filters.append(f"[{t}:v]format=rgba,fade=in:st=0.1:d=0.45:alpha=1[t{i}]")
            filters.append(f"[z{i}][t{i}]overlay=0:'70*max(0,1-(t-0.1)/0.45)':eval=frame:shortest=1,"
                           f"format=yuv420p[s{i}]")
            vlabels.append(f"[s{i}]")
        base = 2 * len(imgs)
        for i, (vp, d) in enumerate(zip(voices, durs, strict=True)):
            if vp:
                inputs += ["-i", vp]
                filters.append(f"[{base}:a]aresample=44100,aformat=channel_layouts=stereo,adelay=150|150,"
                               f"apad,atrim=0:{d}[a{i}]")
                base += 1
            else:
                filters.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{d}[a{i}]")
            alabels.append(f"[a{i}]")
        total = sum(durs)
        filters.append("".join(vlabels) + f"concat=n={len(vlabels)}:v=1:a=0[vout]")
        filters.append("".join(alabels) + f"concat=n={len(alabels)}:v=0:a=1[voice]")
        if with_music:
            mp = music(os.path.join(tmp, "music.wav"), total)
            inputs += ["-i", mp]
            vol = "0.22" if any(voices) else "0.7"
            filters.append(f"[{base}:a]volume={vol}[bgm];[voice][bgm]amix=inputs=2:duration=first:normalize=0[aout]")
        else:
            filters.append("[voice]anull[aout]")
        out = os.path.join(tmp, "motion.mp4")
        _run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-r", "30",
              "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-t", f"{total:.2f}", out])
        cover = os.path.join(tmp, "cover.jpg")
        _run(["ffmpeg", "-y", "-ss", "1.2", "-i", out, "-frames:v", "1", "-q:v", "2", cover], timeout=120)
        video = _save(company, out, f"motion-{campaign.pk}.mp4", user, campaign.title)
        cap = _save(company, cover, f"capa-motion-{campaign.pk}.jpg", user, f"Capa · {campaign.title}", "arte")
        return video, cap, {"narration": any(voices), "duration": round(total, 1)}


def _save(company, path, name, user, title, category="geral"):
    with open(path, "rb") as fh:
        return create_asset_from_bytes(company, fh.read(), name, user, category=category, title=title[:150])


# Editor automático ---------------------------------------------------------------

def _streams(src, meta):
    """(tem áudio, largura, altura) já considerando a rotação gravada pelo celular."""
    import json

    try:
        info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", src],
                                         capture_output=True, text=True, timeout=60, check=False).stdout or "{}")
    except ValueError:
        info = {}
    streams = info.get("streams", [])
    has_audio = any(st.get("codec_type") == "audio" for st in streams)
    video = next((st for st in streams if st.get("codec_type") == "video"), {})
    w, h = video.get("width") or meta.get("width") or 1080, video.get("height") or meta.get("height") or 1920
    rot = abs(int(float((video.get("tags") or {}).get("rotate", 0) or 0)))
    for sd in video.get("side_data_list") or []:
        if "rotation" in sd:
            rot = abs(int(float(sd["rotation"])))
    if rot % 180 == 90:
        w, h = h, w
    return has_audio, w, h


def _speech_segments(src, duration, noise="-32dB", min_silence=0.45, pad=0.12):
    res = subprocess.run(["ffmpeg", "-hide_banner", "-i", src, "-af", f"silencedetect=noise={noise}:d={min_silence}",
                          "-f", "null", "-"], capture_output=True, text=True, timeout=600, check=False)
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", res.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", res.stderr)]
    if not starts:
        return [(0.0, duration)], 0.0
    segs, cur = [], 0.0
    for i, s in enumerate(starts):
        if s - cur > 0.25:
            segs.append((max(0.0, cur - pad), min(duration, s + pad)))
        cur = ends[i] if i < len(ends) else duration
    if duration - cur > 0.25:
        segs.append((max(0.0, cur - pad), duration))
    merged = []
    for a, b in segs:
        if merged and a - merged[-1][1] < 0.2:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    merged = [(a, b) for a, b in merged if b - a >= 0.35][:80] or [(0.0, duration)]
    removed = duration - sum(b - a for a, b in merged)
    return merged, round(max(0.0, removed), 1)


def auto_edit(campaign, asset, user, *, cut_silence=True, captions=True, zoom=True, with_music=True):
    """Gravação crua → Reels: corta silêncios, enquadra 9:16, zoom alternado, legenda automática e trilha."""
    if not asset or not asset.is_video:
        raise MediaError("Escolha um vídeo gravado da biblioteca.")
    company = campaign.company
    src, is_tmp = _local_path(asset.file)
    try:
        meta = probe_video(src)
        duration = float(meta.get("duration") or 0)
        if duration < 2:
            raise MediaError("O vídeo é curto demais.")
        if duration > 600:
            raise MediaError("Envie um vídeo de até 10 minutos.")
        has_audio, w, h = _streams(src, meta)
        segs, removed = _speech_segments(src, duration) if (cut_silence and has_audio) else ([(0.0, duration)], 0.0)
        vertical = h >= w
        with tempfile.TemporaryDirectory() as tmp:
            filters, labels = [], []
            for i, (a, b) in enumerate(segs):
                frame = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}" if vertical else
                         f"split[fa{i}][fb{i}];[fa{i}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                         f"scale=270:480,boxblur=10:2,scale={W}:{H}[bg{i}];[fb{i}]scale={W}:{H}:"
                         f"force_original_aspect_ratio=decrease[fg{i}];[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2")
                z = f",scale={int(W * 1.09)}:{int(H * 1.09)},crop={W}:{H}" if zoom and i % 2 == 1 else ""
                filters.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,{frame}{z},setsar=1,"
                               f"fps=30[v{i}]")
                if has_audio:
                    filters.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,"
                                   f"afade=t=in:d=0.03,aresample=44100[a{i}]")
                    labels.append(f"[v{i}][a{i}]")
                else:
                    labels.append(f"[v{i}]")
            filters.append("".join(labels) + f"concat=n={len(segs)}:v=1:a={1 if has_audio else 0}"
                           + ("[cv][ca]" if has_audio else "[cv]"))
            cut = os.path.join(tmp, "cut.mp4")
            cmd = ["ffmpeg", "-y", "-i", src, "-filter_complex", ";".join(filters), "-map", "[cv]"]
            if has_audio:
                cmd += ["-map", "[ca]", "-c:a", "aac", "-b:a", "160k"]
            _run(cmd + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", cut])
            final_dur = _duration(cut)
            if final_dur > 180:
                raise MediaError(f"Depois dos cortes o vídeo ficou com {int(final_dur)}s; o Reels aceita até 180s.")
            caps, words = [], None
            if captions and has_audio:
                mp3 = os.path.join(tmp, "voice.mp3")
                _run(["ffmpeg", "-y", "-i", cut, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", mp3], timeout=300)
                words = transcribe(company, mp3)
                if words:
                    caps = group_words(words)
            ass = ass_file(os.path.join(tmp, "subs.ass"), caps, hook=campaign.hook, accent=company.accent_color)
            vf = f"subtitles={ass}:fontsdir={FONTS}"
            out = os.path.join(tmp, "editado.mp4")
            cmd = ["ffmpeg", "-y", "-i", cut]
            if with_music:
                cmd += ["-i", music(os.path.join(tmp, "music.wav"), final_dur + 1)]
                if has_audio:
                    af = "[1:a]volume=0.12[m];[0:a][m]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-15[aout]"
                else:
                    af = "[1:a]volume=0.8,atrim=0:" + f"{final_dur:.2f}[aout]"
                cmd += ["-filter_complex", f"[0:v]{vf}[vout];{af}", "-map", "[vout]", "-map", "[aout]"]
            else:
                cmd += ["-vf", vf] + (["-map", "0:v", "-map", "0:a"] if has_audio else [])
            _run(cmd + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out])
            cover = os.path.join(tmp, "cover.jpg")
            _run(["ffmpeg", "-y", "-ss", "0.6", "-i", out, "-frames:v", "1", "-q:v", "2", cover], timeout=120)
            video = _save(company, out, f"reels-editado-{campaign.pk}.mp4", user, f"Editado · {campaign.title}")
            cap = _save(company, cover, f"capa-editado-{campaign.pk}.jpg", user, f"Capa · {campaign.title}", "arte")
            info = {"segments": len(segs), "silence_removed": removed, "duration": round(final_dur, 1),
                    "captions": len(caps), "captions_available": words is not None or not captions}
            return video, cap, info
    finally:
        if is_tmp:
            os.unlink(src)


# Carrossel e post -------------------------------------------------------------------

def _slide(company, title, text, idx, total, *, cover=False, cta=None):
    primary, dark, accent, light = (_rgb(company.primary_color), _rgb(company.dark_color, (15, 23, 42)),
                                    _rgb(company.accent_color, (16, 185, 129)), _rgb(company.light_color, (248, 250, 252)))
    if cover or cta is not None:
        img = Image.new("RGB", (CW, CH), dark)
        grad = Image.linear_gradient("L").resize((CW, CH))
        img = Image.composite(Image.new("RGB", (CW, CH), primary), img, grad.point(lambda v: int(v * 0.8)))
        fg, sub = (255, 255, 255), (235, 238, 245)
    else:
        img = Image.new("RGB", (CW, CH), light)
        fg, sub = dark, tuple(int(c * 0.75) for c in dark)
    d = ImageDraw.Draw(img)
    if not cover and cta is None:
        d.rectangle((0, 0, 18, CH), fill=primary)
        emoji.text(d, (90, 110), f"{idx:02d}", font=_font(54), fill=accent)
    f, lines = _fit(d, title or "", CW - 180, 520 if cover else 420, 104 if cover else 84, 48)
    lead = int(f.size * 1.15)
    fb, blines = (_fit(d, text, CW - 180, 560, 54, 34, bold=False, lead=1.35) if text else (None, []))
    blead = int(fb.size * 1.35) if fb else 0
    block = lead * len(lines) + (30 + blead * len(blines) if blines else 0)
    y = max(200, (CH - block) // 2 - (60 if cta else 0))
    for ln in lines:
        emoji.text(d, (90, y), ln, font=f, fill=fg)
        y += lead
    if blines:
        y += 30
        for ln in blines:
            emoji.text(d, (90, y), ln, font=fb, fill=sub)
            y += blead
    if cta:
        d.rounded_rectangle((90, CH - 300, CW - 90, CH - 190), radius=55, fill=accent)
        emoji.text(d, (CW / 2, CH - 245), cta, font=_font(44), fill=(255, 255, 255), anchor="mm")
    foot = _font(30, bold=False)
    emoji.text(d, (90, CH - 90), company.trade_name, font=foot, fill=fg if (cover or cta is not None) else sub,
               anchor="lm")
    if idx < total:
        emoji.text(d, (CW - 90, CH - 90), "arraste »", font=foot, fill=fg if (cover or cta is not None) else sub,
               anchor="rm")
    if company.logo:
        try:
            with company.logo.open("rb") as fh:
                lg = Image.open(fh).convert("RGBA")
                lg.thumbnail((180, 110))
                img.paste(lg, (CW - 90 - lg.width, 70), lg)
        except Exception:  # noqa: BLE001
            pass
    return img


def render_carousel(campaign, user):
    company = campaign.company
    slides = (campaign.texts or {}).get("carrossel") or []
    if len(slides) < 2:
        raise MediaError("O Copywriter ainda não escreveu o carrossel.")
    contact = company.whatsapp and f"WhatsApp {company.whatsapp}" or "Fale com a gente no direct"
    assets = []
    total = len(slides)
    for i, s in enumerate(slides, start=1):
        img = _slide(company, s.get("titulo", ""), s.get("texto", ""), i, total, cover=i == 1,
                     cta=contact if i == total else None)
        with tempfile.NamedTemporaryFile(suffix=".jpg") as fh:
            img.save(fh.name, "JPEG", quality=92)
            fh.seek(0)
            assets.append(create_asset_from_bytes(company, fh.read(), f"carrossel-{campaign.pk}-{i}.jpg", user,
                                                  category="arte", title=f"{campaign.title} · slide {i}"))
    return assets


def render_post(campaign, user):
    company = campaign.company
    texts = campaign.texts or {}
    page = texts.get("pagina") or {}
    img = _slide(company, campaign.hook or page.get("titulo") or campaign.title, page.get("subtitulo", ""), 1, 1,
                 cover=True)
    with tempfile.NamedTemporaryFile(suffix=".jpg") as fh:
        img.save(fh.name, "JPEG", quality=92)
        fh.seek(0)
        return create_asset_from_bytes(company, fh.read(), f"post-{campaign.pk}.jpg", user, category="arte",
                                       title=f"{campaign.title} · post")
