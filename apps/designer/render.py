"""Renderizador de artes para Instagram (stories 1080x1920 e feed 1080x1350).

Reaproveita a fotografia de uma arte existente: localiza o bloco de foto (região com textura,
cercada por fundo liso) e monta uma nova composição com tipografia, cores por segmento e
chamada para ação. Usado pelo comando ``aplicar_pacote_conteudo``.
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from apps.core import emoji_text as emoji

FONT_DIR = Path(__file__).resolve().parent / "fonts"

STORY = (1080, 1920)
FEED = (1080, 1350)


@dataclass(frozen=True)
class Theme:
    bg: str
    bg2: str
    surface: str
    accent: str
    on_accent: str
    text: str
    muted: str
    line: str
    tag: str
    dark: bool = True


THEMES = {
    "barbearia": Theme("#15110E", "#241B14", "#211A15", "#E5AE45", "#1A1208", "#FFFFFF", "#D7CDC1", "#3A2F26",
                       "BARBEARIA"),
    "odontologia": Theme("#F6FAFC", "#E3F5F3", "#FFFFFF", "#0FA3A3", "#FFFFFF", "#0B1B33", "#475569", "#D5E1E8",
                         "ODONTOLOGIA", dark=False),
    "automotiva": Theme("#0A1122", "#13234A", "#121C33", "#3EC6F0", "#04121C", "#FFFFFF", "#AFBBD0", "#24314F",
                        "ESTÉTICA AUTOMOTIVA"),
    "geral": Theme("#17133A", "#2B2275", "#221C52", "#34D399", "#052016", "#FFFFFF", "#C9C5EA", "#3A3375",
                   "NOVIDADE"),
}


def _lum(hexcolor):
    r, g, b = (c / 255 for c in hex_rgb(hexcolor))
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _valid(c):
    c = (c or "").strip()
    if len(c) == 7 and c.startswith("#"):
        try:
            int(c[1:], 16)
            return c.upper()
        except ValueError:
            pass
    return None


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(rgb)


def brand_theme(primary, secondary=None, accent=None, dark=None, light=None, tag_text="NOVIDADE") -> Theme:
    """Tema escuro montado com as cores cadastradas da marca (qualquer ramo)."""
    primary = _valid(primary) or "#7C3AED"
    bg = _valid(dark) or "#0F172A"
    if _lum(bg) > 0.12:  # "cor escura" clara demais: escurece a primária
        bg = _hex(mix(primary, "#000000", 0.82))
    text = _valid(light) or "#FFFFFF"
    if _contrast(text, bg) < 7:
        text = "#FFFFFF"
    def vivid(c):
        rgb = hex_rgb(c)
        return max(rgb) - min(rgb) > 40  # ignora branco, preto e cinzas como cor de destaque

    options = [c for c in (_valid(accent), primary, _valid(secondary)) if c and vivid(c)]
    acc = next((c for c in options if _contrast(c, bg) >= 3), None)
    if acc is None:  # nenhuma cor viva da marca aparece no fundo: clareia a primária
        acc = _hex(mix(primary, "#FFFFFF", 0.45))
    on_accent = "#FFFFFF" if _contrast("#FFFFFF", acc) >= _contrast("#0B0B0B", acc) else "#0B0B0B"
    return Theme(bg=bg, bg2=_hex(mix(bg, primary, 0.5)), surface=_hex(mix(bg, primary, 0.18)), accent=acc,
                 on_accent=on_accent, text=text, muted=_hex(mix(text, bg, 0.25)), line=_hex(mix(bg, text, 0.16)),
                 tag=tag_text)


def company_theme(company, niche="geral") -> Theme:
    """Estilos de nicho continuam disponíveis; "geral" usa as cores da própria empresa."""
    if niche in THEMES and niche != "geral":
        return THEMES[niche]
    seg = (getattr(company, "segment", "") or "").strip().upper()[:28]
    return brand_theme(company.primary_color, company.secondary_color, company.accent_color, company.dark_color,
                       company.light_color, seg or "NOVIDADE")


def mix(c1, c2, t):
    a, b = hex_rgb(c1), hex_rgb(c2)
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def font(name, size):
    return ImageFont.truetype(str(FONT_DIR / name), size)


def hex_rgb(h, alpha=None):
    h = h.lstrip("#")
    rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    return rgb + (alpha,) if alpha is not None else rgb


# ---------------------------------------------------------------- detecção da foto

def detect_photo_box(img: Image.Image):
    """Retorna (x0, y0, x1, y1) do bloco de foto mais alto da arte de origem."""
    w, h = img.size
    small = img.convert("RGB").resize((w // 4, h // 4), Image.BILINEAR)
    sw, sh = small.size
    px = small.load()

    def differs(a, b):
        return sum(abs(a[i] - b[i]) for i in range(3)) > 40

    def row_frac(y):
        ref = px[6, y]  # margem esquerda = cor de fundo daquela linha
        xs = range(sw // 8, sw - sw // 8)
        return sum(differs(px[x, y], ref) for x in xs) / len(xs)

    limit = int(sh * 0.62)
    fr = [row_frac(y) for y in range(sh)]
    start = next((y for y in range(limit) if fr[y] > 0.8 and fr[min(y + 3, sh - 1)] > 0.8), None)
    if start is None:
        return None
    end = start
    while end + 1 < sh and fr[end + 1] > 0.6:
        end += 1
    run = range(start + 2, end - 1)
    if len(run) < 30:
        return None

    def col_frac(x):
        return sum(differs(px[x, y], px[6, y]) for y in run) / len(run)

    mid = sw // 2
    x0 = mid
    while x0 > 0 and col_frac(x0 - 1) > 0.5:
        x0 -= 1
    x1 = mid
    while x1 < sw - 1 and col_frac(x1 + 1) > 0.5:
        x1 += 1
    x0, x1 = x0 * 4, (x1 + 1) * 4
    if x0 > 20:  # moldura centralizada: a faixa decorativa à direita não faz parte da foto
        x1 = min(x1, w - x0)
    box = (x0, start * 4, x1, (end + 1) * 4)
    if (box[2] - box[0]) < w * 0.5:
        return None
    return box


def band_bottom(img: Image.Image):
    """Fim da faixa de foto em largura total: primeira sequência de linhas lisas abaixo de 20% da altura."""
    small = img.convert("L").resize((img.width // 4, img.height // 4))
    sw, sh = small.size
    px = small.load()

    def flat(y):
        vals = [px[x, y] for x in range(0, sw, 2)]
        m = sum(vals) / len(vals)
        return max(abs(v - m) for v in vals) < 14

    for y in range(int(sh * 0.2), int(sh * 0.7)):
        if flat(y) and flat(y + 1) and flat(y + 2):
            return max(y * 4 - 8, 100)
    return int(img.height * 0.4)


def find_badge(img: Image.Image, region):
    """Localiza o selo branco do logotipo dentro de `region` (x0, y0, x1, y1).

    Procura o primeiro bloco totalmente branco a partir do canto superior esquerdo e expande a
    região branca conectada a ele (flood fill); o retângulo envolvente é o selo."""
    crop = img.crop(region).convert("L")
    mask = crop.point(lambda v: 255 if v > 236 else 0)
    w, h = mask.size
    px = mask.load()
    seed = None
    for d in range(0, min(w, h) - 14, 3):  # varre em diagonais a partir do canto
        for x in range(0, d + 1, 3):
            y = d - x
            if all(px[x + i, y + j] == 255 for i in range(0, 14, 3) for j in range(0, 14, 3)):
                seed = (x + 7, y + 7)
                break
        if seed:
            break
    if seed is None:
        return None
    ImageDraw.floodfill(mask, seed, 128)
    comp = mask.point(lambda v: 255 if v == 128 else 0)
    bbox = comp.getbbox()
    if not bbox or not (60 <= bbox[2] - bbox[0] <= 280) or not (50 <= bbox[3] - bbox[1] <= 230):
        return None
    return (region[0] + bbox[0], region[1] + bbox[1], region[0] + bbox[2], region[1] + bbox[3])


def extract_photo(img: Image.Image, template: str = "auto"):
    """Retorna (foto, logo) — o logo é o selo branco recortado da arte antiga, quando existir."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    if template == "faixa":  # arte com foto em largura total no topo
        bottom = band_bottom(img)
        left = 0
        if img.height <= 1400:  # feed: a faixa termina antes do cartão flutuante
            bottom = min(bottom, int(img.height * 0.40))
        else:  # story: o selo antigo fica no meio da lateral esquerda; a foto começa depois dele
            left = 250
        photo = img.crop((left, 0, img.width, bottom))
        region = (0, 0, 360, min(bottom, 520))
    else:
        box = detect_photo_box(img)
        if box is None:
            box = (0, 0, img.width, int(img.height * 0.45))
        x0, y0, x1, y1 = box
        inset = 26  # remove os cantos arredondados da moldura antiga
        photo = img.crop((x0 + inset, y0 + inset, x1 - inset, y1 - inset))
        region = (x0, y0, x0 + 300, y0 + 240)
    badge = find_badge(img, region)
    logo = img.crop((badge[0] + 18, badge[1] + 16, badge[2] - 18, badge[3] - 16)) if badge else None
    return photo, logo


def corner_tabs(canvas, card, logo, counter, theme):
    """Abas nos cantos do cartão: logotipo (esq.) e contador do carrossel (dir.).

    Também cobrem o selo e o contador que vinham impressos na foto antiga."""
    draw = ImageDraw.Draw(canvas)
    x0, y0, x1, _ = card
    tab = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(tab)
    lw, lh = 250, 200
    td.rounded_rectangle((x0, y0, x0 + lw, y0 + lh), radius=40, fill=(255, 255, 255, 255))
    td.rectangle((x0, y0, x0 + 60, y0 + lh), fill=(255, 255, 255, 255))
    td.rectangle((x0, y0, x0 + lw, y0 + 60), fill=(255, 255, 255, 255))
    if counter:
        cw, ch = 270, 120
        td.rounded_rectangle((x1 - cw, y0, x1, y0 + ch), radius=40, fill=(12, 16, 30, 255))
        td.rectangle((x1 - 60, y0, x1, y0 + ch), fill=(12, 16, 30, 255))
        td.rectangle((x1 - cw, y0, x1, y0 + 60), fill=(12, 16, 30, 255))
    # recorta as abas no formato do cartão (cantos externos arredondados)
    clip = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(clip).rounded_rectangle(card, radius=40, fill=255)
    alpha = Image.composite(tab.getchannel("A"), Image.new("L", canvas.size, 0), clip)
    tab.putalpha(alpha)
    canvas.alpha_composite(tab)
    if logo is not None:
        lg = logo.copy()
        lg.thumbnail((lw - 40, lh - 40), Image.LANCZOS)
        canvas.paste(lg, (x0 + (lw - lg.width) // 2 + 6, y0 + (lh - lg.height) // 2 + 4))
    else:
        emoji.text(draw, (x0 + lw / 2, y0 + lh / 2), "", font=font("Poppins-Bold.ttf", 40), fill="#1E2A78",
                  anchor="mm")
    if counter:
        emoji.text(draw, (x1 - 135 + 8, y0 + 62), counter, font=font("Inter-Bold.otf", 36), fill="#FFFFFF", anchor="mm")


def brand_visual(size, theme: Theme, word=""):
    """Imagem de marca (gradiente + formas) usada quando a arte não tem foto."""
    w, h = size
    img = Image.new("RGBA", size, hex_rgb(theme.bg2, 255))
    lin = Image.linear_gradient("L")
    grad = ImageChops.add(lin.resize(size), lin.rotate(90).transpose(Image.FLIP_LEFT_RIGHT).resize(size), scale=2)
    img.paste(Image.new("RGBA", size, hex_rgb(theme.accent, 255)), (0, 0), grad.point(lambda v: int(v * 0.6)))
    deco = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(deco)
    for cx, cy, r in [(0.92, 0.1, 0.3), (0.05, 0.95, 0.36)]:
        d.ellipse((w * cx - w * r, h * cy - w * r, w * cx + w * r, h * cy + w * r), outline=hex_rgb(theme.text, 45),
                  width=5)
    img.alpha_composite(deco)
    d = ImageDraw.Draw(img)
    if word:
        fnt = font("Poppins-Bold.ttf", 200)
        while emoji.length(d, word, font=fnt) > w * 0.85 and fnt.size > 60:
            fnt = font("Poppins-Bold.ttf", fnt.size - 10)
        emoji.text(d, (w / 2, h / 2), word, font=fnt, fill=hex_rgb(theme.text, 235), anchor="mm")
    return img.convert("RGB")


def cover(photo: Image.Image, size, anchor=(0.0, 0.0)):
    if photo is None:
        return brand_visual(size, THEMES["geral"])
    """Redimensiona para cobrir `size`, mantendo o canto indicado por `anchor` (0..1)."""
    tw, th = size
    scale = max(tw / photo.width, th / photo.height)
    nw, nh = round(photo.width * scale), round(photo.height * scale)
    resized = photo.resize((nw, nh), Image.LANCZOS)
    left = round((nw - tw) * anchor[0])
    top = round((nh - th) * anchor[1])
    out = resized.crop((left, top, left + tw, top + th))
    if scale > 1.05:
        out = out.filter(ImageFilter.UnsharpMask(radius=1.6, percent=60, threshold=2))
    return out


# ---------------------------------------------------------------- tipografia

def _words(text, highlight):
    """Divide em palavras marcando as que fazem parte do destaque."""
    out = []
    lo = text.lower().find(highlight.lower()) if highlight else -1
    hi = lo + len(highlight) if lo >= 0 else -1
    pos = 0
    for word in text.split(" "):
        idx = text.find(word, pos)
        pos = idx + len(word)
        out.append((word, lo >= 0 and idx < hi and pos > lo))
    return out


def wrap(draw, text, fnt, width, highlight=""):
    lines, cur = [], []
    for word, hl in _words(text, highlight):
        trial = " ".join(w for w, _ in cur + [(word, hl)])
        if cur and emoji.length(draw, trial, font=fnt) > width:
            lines.append(cur)
            cur = [(word, hl)]
        else:
            cur.append((word, hl))
    if cur:
        lines.append(cur)
    return lines


def fit_text(draw, text, fname, size, min_size, width, max_lines, highlight=""):
    while True:
        fnt = font(fname, size)
        lines = wrap(draw, text, fnt, width, highlight)
        if len(lines) <= max_lines or size <= min_size:
            return fnt, lines
        size -= 4


def draw_lines(draw, xy, lines, fnt, color, accent, leading):
    x, y = xy
    space = emoji.length(draw, " ", font=fnt)
    for line in lines:
        cx = x
        for word, hl in line:
            emoji.text(draw, (cx, y), word, font=fnt, fill=accent if hl else color)
            cx += emoji.length(draw, word, font=fnt) + space
        y += leading
    return y


# ---------------------------------------------------------------- elementos

def rounded_mask(size, radius):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return m


def paste_card(canvas, photo, box, radius, theme):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((x0 + 6, y0 + 22, x1 - 6, y1 + 22), radius=radius,
                         fill=(0, 0, 0, 120 if theme.dark else 30))
    shadow = shadow.filter(ImageFilter.GaussianBlur(26))
    canvas.alpha_composite(shadow)
    canvas.paste(photo.resize((w, h)) if photo.size != (w, h) else photo, (x0, y0), rounded_mask((w, h), radius))


def background(size, theme):
    w, h = size
    base = Image.new("RGBA", size, hex_rgb(theme.bg, 255))
    mask = Image.new("L", size, 0)
    md = ImageDraw.Draw(mask)
    md.ellipse((w * 0.35, -h * 0.18, w * 1.35, h * 0.42), fill=255)
    md.ellipse((-w * 0.5, h * 0.72, w * 0.45, h * 1.25), fill=150)
    mask = mask.filter(ImageFilter.GaussianBlur(150))
    base.paste(Image.new("RGBA", size, hex_rgb(theme.bg2, 255)), (0, 0), mask)
    return base


def tag(draw, xy, text, theme, size=30):
    fnt = font("Inter-Bold.otf", size)
    x, y = xy
    tw = emoji.length(draw, text, font=fnt)
    pad_x, h = 26, size + 30
    draw.rounded_rectangle((x, y, x + tw + pad_x * 2 + 26, y + h), radius=h // 2, fill=mix(theme.bg, theme.accent, 0.16))
    draw.ellipse((x + pad_x - 4, y + h / 2 - 7, x + pad_x + 10, y + h / 2 + 7), fill=theme.accent)
    emoji.text(draw, (x + pad_x + 26, y + h / 2), text, font=fnt, fill=theme.accent, anchor="lm")
    return y + h


def arrow_circle(draw, center, r, theme):
    cx, cy = center
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=theme.accent)
    s = r * 0.42
    draw.line((cx - s, cy, cx + s, cy), fill=theme.on_accent, width=max(4, r // 8))
    draw.line((cx + s * 0.25, cy - s * 0.7, cx + s, cy, cx + s * 0.25, cy + s * 0.7),
              fill=theme.on_accent, width=max(4, r // 8), joint="curve")



def to_jpeg(canvas: Image.Image) -> bytes:
    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, "JPEG", quality=92, subsampling=0, progressive=True)
    return buf.getvalue()


# ---------------------------------------------------------------- composições

def render_story(photo, logo, spec, theme: Theme) -> bytes:
    """spec: titulo, destaque, texto, cta, cta_detalhe."""
    canvas = background(STORY, theme)
    draw = ImageDraw.Draw(canvas)
    card = (60, 240, 1020, 860)
    size = (card[2] - card[0], card[3] - card[1])
    paste_card(canvas, cover(photo, size) if photo is not None else brand_visual(size, theme, spec.get("visual", "")),
               card, 40, theme)
    corner_tabs(canvas, card, logo, None, theme)
    y = tag(draw, (60, 920), spec.get("tag") or theme.tag, theme)
    hfnt, hlines = fit_text(draw, spec["titulo"], "Poppins-Bold.ttf", 92, 66, 950, 3, spec.get("destaque", ""))
    y = draw_lines(draw, (56, y + 28), hlines, hfnt, theme.text, theme.accent, int(hfnt.size * 1.12))
    if spec.get("texto"):
        bfnt, blines = fit_text(draw, spec["texto"], "Inter-Medium.otf", 44, 36, 930, 4)
        draw_lines(draw, (60, y + 26), blines, bfnt, theme.muted, theme.muted, int(bfnt.size * 1.38))
    # chamada para ação
    cta_box = (60, 1500, 1020, 1660)
    draw.rounded_rectangle(cta_box, radius=40, fill=theme.surface, outline=theme.line, width=2)
    arrow_circle(draw, (cta_box[0] + 86, (cta_box[1] + cta_box[3]) // 2), 46, theme)
    cfnt = font("Poppins-Bold.ttf", 40)
    sfnt = font("Inter-Medium.otf", 30)
    tx = cta_box[0] + 160
    cta = spec.get("cta") or "Saiba mais"
    while emoji.length(draw, cta, font=cfnt) > 780 and cfnt.size > 30:
        cfnt = font("Poppins-Bold.ttf", cfnt.size - 2)
    emoji.text(draw, (tx, cta_box[1] + 44), cta, font=cfnt, fill=theme.text)
    emoji.text(draw, (tx, cta_box[1] + 100), spec.get("cta_detalhe") or "", font=sfnt,
              fill=theme.muted)
    return to_jpeg(canvas)


def render_feed(photo, logo, spec, theme: Theme, index=1, total=1) -> bytes:
    """Capa/post único (index=1) ou slide de dica do carrossel (index>1)."""
    canvas = background(FEED, theme)
    draw = ImageDraw.Draw(canvas)
    is_tip = index > 1
    card = (60, 60, 1020, 470 if is_tip else 600)
    size = (card[2] - card[0], card[3] - card[1])
    paste_card(canvas, cover(photo, size) if photo is not None else brand_visual(size, theme, spec.get("visual", "")),
               card, 40, theme)
    corner_tabs(canvas, card, logo, f"{index:02d} / {total:02d}" if total > 1 else None, theme)
    y = card[3] + 48
    num = spec.get("numero", f"{index - 1:02d}")
    if is_tip and not num:  # slide sem numeração (ex.: mensagens comemorativas)
        y = tag(draw, (60, y), spec.get("tag") or theme.tag, theme) + 20
        hfnt, hlines = fit_text(draw, spec["titulo"], "Poppins-Bold.ttf", 72, 52, 960, 2, spec.get("destaque", ""))
    elif is_tip:
        nfnt = font("Poppins-Bold.ttf", 120)
        emoji.text(draw, (56, y - 26), num, font=nfnt, fill=theme.accent)
        nx = 56 + emoji.length(draw, num, font=nfnt) + 28
        lfnt = font("Inter-Bold.otf", 30)
        emoji.text(draw, (nx, y + 30), spec.get("tag") or theme.tag, font=lfnt, fill=theme.muted)
        draw.line((nx, y + 86, 1020, y + 86), fill=theme.line, width=3)
        y += 132
        hfnt, hlines = fit_text(draw, spec["titulo"], "Poppins-Bold.ttf", 70, 52, 960, 2, spec.get("destaque", ""))
    else:
        y = tag(draw, (60, y), spec.get("tag") or theme.tag, theme) + 20
        hfnt, hlines = fit_text(draw, spec["titulo"], "Poppins-Bold.ttf", 82, 58, 960, 3, spec.get("destaque", ""))
    y = draw_lines(draw, (56, y), hlines, hfnt, theme.text, theme.accent, int(hfnt.size * 1.12))
    if spec.get("texto"):
        bfnt, blines = fit_text(draw, spec["texto"], "Inter-Medium.otf", 40, 32, 950, 4 if is_tip else 3)
        draw_lines(draw, (60, y + 26), blines, bfnt, theme.muted, theme.muted, int(bfnt.size * 1.38))
    # rodapé
    draw.line((60, 1222, 1020, 1222), fill=theme.line, width=2)
    ffnt = font("Inter-Bold.otf", 32)
    if total > 1 and index < total:
        foot = "Deslize para continuar"
    elif total > 1:
        foot = spec.get("rodape") or "Salve para consultar depois"
    else:
        foot = spec.get("rodape") or ""
    emoji.text(draw, (60, 1284), foot, font=ffnt, fill=theme.text, anchor="lm")
    arrow_circle(draw, (982, 1284), 38, theme)
    if total > 1:
        dx = 982 - 38 - 40 - (total - 1) * 30
        for i in range(total):
            fill = theme.accent if i == index - 1 else theme.line
            draw.ellipse((dx + i * 30 - 7, 1277, dx + i * 30 + 7, 1291), fill=fill)
    return to_jpeg(canvas)
