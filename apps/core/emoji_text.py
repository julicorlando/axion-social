"""Texto com emoji colorido nas artes geradas (Pillow não desenha emoji com as fontes da marca).

Divide o texto em trechos normais e emojis; os emojis são desenhados com a Noto Color Emoji
(pacote fonts-noto-color-emoji) e reduzidos ao tamanho da letra. Sem a fonte instalada, os emojis
são removidos para não aparecerem como quadradinhos.
"""

import os
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

EMOJI_FONT_PATHS = [
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
]
_JOIN = {0x200D, 0xFE0F, 0xFE0E, 0x20E3}


def _is_emoji(cp):
    return (0x1F000 <= cp <= 0x1FAFF or 0x2600 <= cp <= 0x27BF or 0x2B00 <= cp <= 0x2BFF
            or 0x2300 <= cp <= 0x23FF or cp in (0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122, 0x2139, 0x3030, 0x303D))


def split(text):
    """[(é_emoji, trecho)] mantendo sequências (ZWJ, tons de pele, bandeiras) juntas."""
    runs, buf, i, n = [], "", 0, len(text or "")
    while i < n:
        cp = ord(text[i])
        if _is_emoji(cp) or (cp in _JOIN and runs and runs[-1][0] and not buf):
            if buf:
                runs.append((False, buf))
                buf = ""
            seq = text[i]
            i += 1
            while i < n:
                c = ord(text[i])
                if c in _JOIN or 0x1F3FB <= c <= 0x1F3FF or 0xE0020 <= c <= 0xE007F:
                    seq += text[i]
                    i += 1
                    if c == 0x200D and i < n:
                        seq += text[i]
                        i += 1
                elif 0x1F1E6 <= ord(seq[0]) <= 0x1F1FF and 0x1F1E6 <= c <= 0x1F1FF and len(seq) == 1:
                    seq += text[i]
                    i += 1
                else:
                    break
            runs.append((True, seq))
        else:
            buf += text[i]
            i += 1
    if buf:
        runs.append((False, buf))
    return runs


@lru_cache(maxsize=1)
def _emoji_font():
    for p in EMOJI_FONT_PATHS:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, 109)
            except OSError:
                continue
    return None


@lru_cache(maxsize=512)
def _glyph(seq, size):
    f = _emoji_font()
    if f is None:
        return None
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    box = probe.textbbox((0, 0), seq, font=f, embedded_color=True)
    w, h = max(1, box[2] - box[0]), max(1, box[3] - box[1])
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((-box[0], -box[1]), seq, font=f, embedded_color=True)
    s = max(1, int(size * 1.05))
    return im.resize((max(1, round(w * s / h)), s), Image.LANCZOS)


def without_emoji(text):
    return "".join(t for e, t in split(text) if not e).replace("  ", " ").strip()


def length(draw, text, font=None):
    """Largura do texto considerando os emojis."""
    if _emoji_font() is None:
        return draw.textlength(without_emoji(text), font=font)
    total = 0.0
    for is_e, t in split(text):
        if is_e:
            g = _glyph(t, font.size)
            total += (g.width if g else 0) + font.size * 0.08
        else:
            total += draw.textlength(t, font=font)
    return total


def text(draw, xy, txt, font, fill=None, anchor="la", silhouette=False, **kw):
    """Como draw.text, mas desenha emojis coloridos. Suporta âncoras l/m/r + a/m/s."""
    runs = split(txt or "")
    if not any(e for e, _ in runs):
        draw.text(xy, txt, font=font, fill=fill, anchor=anchor, **kw)
        return
    if _emoji_font() is None:
        draw.text(xy, without_emoji(txt), font=font, fill=fill, anchor=anchor, **kw)
        return
    img = draw._image
    h, v = anchor[0], anchor[1] if len(anchor) > 1 else "a"
    width = length(draw, txt, font)
    x = xy[0] - (width / 2 if h == "m" else width if h == "r" else 0)
    asc, desc = font.getmetrics()
    top = {"a": xy[1], "m": xy[1] - (asc + desc) / 2, "s": xy[1] - asc}.get(v, xy[1])
    if isinstance(fill, str):
        from PIL import ImageColor

        fill = ImageColor.getrgb(fill)
    alpha = fill[3] if isinstance(fill, tuple) and len(fill) == 4 else 255
    for is_e, t in runs:
        if is_e:
            g = _glyph(t, font.size)
            if g is None:
                continue
            if silhouette:
                mask = g.getchannel("A").point(lambda a: a * alpha // 255)
                g = Image.new("RGBA", g.size, tuple(fill[:3]) + (0,))
                g.putalpha(mask)
            elif alpha < 255:
                g = g.copy()
                g.putalpha(g.getchannel("A").point(lambda a: a * alpha // 255))
            gy = int(top + (asc - g.height) * 0.75)
            img.alpha_composite(g, (int(x + font.size * 0.04), max(0, gy))) if img.mode == "RGBA" else \
                img.paste(g, (int(x + font.size * 0.04), max(0, gy)), g)
            x += g.width + font.size * 0.08
        else:
            draw.text((x, top), t, font=font, fill=fill, anchor="la", **kw)
            x += draw.textlength(t, font=font)
