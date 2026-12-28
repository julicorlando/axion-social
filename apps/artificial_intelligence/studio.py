import io
import json
import re
from pathlib import Path

import reportlab
from django import forms
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from apps.companies.mixins import company_required
from apps.core import emoji_text as emoji
from apps.media_library.models import MediaAsset
from apps.media_library.services import UploadError, create_asset_from_bytes
from apps.publications.models import PostType, Publication, PublicationMedia

from . import services

SIZES = {"feed": 1350, "square": 1080, "story": 1920}


class StudioForm(forms.Form):
    mode = forms.ChoiceField(label="Resultado", choices=[("image", "Imagem na biblioteca"),
                                                       ("post", "Post com arte e legenda em rascunho")])
    brief = forms.CharField(label="O que deseja criar ou alterar?", max_length=1000, widget=forms.Textarea(attrs={
        "rows": 3, "placeholder": "Ex. Divulgue os horários de sábado, em tons de azul, com uma chamada para agendar."}))
    source = forms.ModelChoiceField(label="Usar post como base (opcional)", queryset=Publication.objects.none(),
                                    required=False, empty_label="Começar do zero")
    photo = forms.ModelChoiceField(label="Imagem da biblioteca (opcional)", queryset=MediaAsset.objects.none(),
                                   required=False, empty_label="Usar imagem do post ou fundo gráfico")
    upload = forms.ImageField(label="Ou enviar uma foto", required=False)
    size = forms.ChoiceField(label="Formato", choices=[("feed", "Feed 1080 × 1350"), ("square", "Quadrado 1080 × 1080"),
                                                       ("story", "Story 1080 × 1920")])
    effect = forms.ChoiceField(label="Tratamento", choices=[("auto", "Escolha da IA"), ("natural", "Natural"),
                                                           ("mono", "Preto e branco"), ("vivid", "Cores vivas")])
    title = forms.CharField(label="Título exato na imagem (opcional)", required=False, max_length=72)
    photo_only = forms.BooleanField(label="Somente foto tratada, sem texto nem marca", required=False)

    def __init__(self, company, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["photo"].queryset = images(company)
        self.fields["source"].queryset = Publication.objects.filter(company=company).order_by("-created_at")

    def clean(self):
        d = super().clean()
        if d.get("upload") and d["upload"].size > 12 * 1024 * 1024:
            self.add_error("upload", "Envie uma foto de até 12 MB.")
        if d.get("photo") and d.get("upload"):
            self.add_error("photo", "Escolha apenas uma imagem.")
        return d


def images(company):
    return MediaAsset.objects.alive().filter(company=company, kind=MediaAsset.KIND_IMAGE)


def source_image(company, d):
    photo = d.get("photo")
    if not photo and d.get("source") and not d.get("upload"):
        photo = images(company).filter(usages__publication=d["source"]).order_by("usages__position").first()
    if not photo and not d.get("upload"):
        if d["photo_only"]:
            raise UploadError("Escolha uma foto para aplicar o tratamento.")
        return None
    with (photo.file.open("rb") if photo else d["upload"]) as stream:
        with Image.open(stream) as im:
            if im.width * im.height > 24000000:
                raise UploadError("Escolha uma imagem de até 24 megapixels.")
            return ImageOps.fit(ImageOps.exif_transpose(im).convert("RGB"), (1080, SIZES[d["size"]]))


def font(size):
    try:
        return ImageFont.truetype(str(Path(reportlab.__file__).parent / "fonts" / "VeraBd.ttf"), size)
    except OSError:
        return ImageFont.load_default(size=size)


def lines(text, face):
    result = [""]
    for word in text.split():
        trial = (result[-1] + " " + word).strip()
        if face.getlength(trial) > 910:
            result.append(word)
        else:
            result[-1] = trial
    return result


def compose(company, d, photo, art, title):
    height = SIZES[d["size"]]
    color = str(art.get("cor", ""))
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        color = company.primary_color if re.fullmatch(r"#[0-9a-fA-F]{6}", company.primary_color) else "#6349DF"
    if photo is not None:
        effect = art.get("efeito") if d["effect"] == "auto" else d["effect"]
        if effect == "mono":
            photo = ImageOps.grayscale(photo).convert("RGB")
        elif effect == "vivid":
            photo = ImageEnhance.Color(photo).enhance(1.45)
        image = ImageEnhance.Contrast(photo).enhance(1.06)
        if not d["photo_only"]:
            shade = Image.linear_gradient("L").resize(image.size).point(lambda v: min(240, 45 + v))
            image.paste("#080D23", (0, 0, 1080, height), shade)
    else:
        gradient = Image.linear_gradient("L").resize((1080, height))
        image = ImageOps.colorize(gradient, color, "#0B1025")
        pen = ImageDraw.Draw(image, "RGBA")
        if art.get("forma") == "ondas":
            for i in range(12):
                pen.arc((-260, -690 + i * 30, 1400, 400 + i * 30), 0, 180, fill=(255, 255, 255, 75), width=4)
        else:
            for i in range(5):
                pen.ellipse((470 + i * 48, -430 + i * 48, 1430 - i * 48, 530 - i * 48), fill=(255, 255, 255, 26))
        image = ImageEnhance.Brightness(image).enhance(0.77)
    if not d["photo_only"]:
        draw = ImageDraw.Draw(image)
        bottom = height - (240 if height == 1920 else 106)
        for size in range(100, 16, -2):
            face = font(size)
            parts = lines(title, face)
            if len(parts) <= 4 and all(face.getlength(line) <= 910 for line in parts):
                break
        y = bottom - 120 - len(parts) * (size + 14)
        draw.rounded_rectangle((82, y - 50, 192, y - 39), radius=5, fill="white")
        for part in parts:
            emoji.text(draw, (78, y), part, font=face, fill="white", stroke_width=1, stroke_fill="#10162B")
            y += size + 14
        label = company.trade_name[:40]
        while label and font(34).getlength(label) > 910:
            label = label[:-1]
        emoji.text(draw, (82, bottom - 52), label, font=font(34), fill="white")
    stream = io.BytesIO()
    image.save(stream, "JPEG", quality=94, optimize=True)
    return stream.getvalue()


def create(request, d):
    company = request.company
    source = d["source"]
    photo = source_image(company, d)
    post = d["mode"] == "post"
    prompt = (
        'Crie uma peça para Instagram. Responda apenas JSON válido com as chaves "titulo" (até 65 caracteres), '
        '"cor" (hexadecimal #RRGGBB), "efeito" (natural, mono ou vivid), "forma" (ondas ou circulos) e '
        '"legenda" (texto pronto para publicar em português). Não descreva a foto. '
        f'Cor padrão {company.primary_color}. Pedido: {d["brief"]}. '
        f'Título obrigatório: {d["title"] or "livre"}. '
        f'Texto de referência a editar: {source.full_caption[:2200] if source else ""}'
    )
    saved = {}

    def finalize(text):
        try:
            art = json.loads(text[text.index("{"):text.rindex("}") + 1])
        except ValueError as exc:
            raise services.AIUnavailable() from exc
        if not isinstance(art, dict) or not art.get("titulo"):
            raise services.AIUnavailable()
        title = " ".join((d["title"] or str(art.get("titulo") or d["brief"])).split())[:72]
        caption = str(art.get("legenda") or "").strip()[:2200]
        if post and not caption:
            raise services.AIUnavailable()
        data = compose(company, d, photo, art, title)
        asset = create_asset_from_bytes(company, data, "axion-ai.jpg", request.user, title=title)
        saved["image"] = asset.uuid
        if post:
            pub = Publication.objects.create(company=company, created_by=request.user, title=title, caption=caption,
                                             timezone=company.timezone, social_account=source.social_account if source else None,
                                             post_type=PostType.STORY if d["size"] == "story" else PostType.IMAGE)
            PublicationMedia.objects.create(publication=pub, asset=asset)
            saved["draft"] = pub.uuid
        return title + ("\n\n" + caption if post else "")

    services.run(company, request.user, "Post" if post else "Imagem", prompt, max_tokens=750, finalize=finalize)
    return saved


@company_required("ai.use")
def editor(request):
    mode = "post" if request.GET.get("modo") == "post" else "image"
    company = request.company
    form = StudioForm(company, request.POST or None, request.FILES or None, initial={"mode": mode})
    if request.method == "POST" and form.is_valid():
        try:
            result = create(request, form.cleaned_data)
            messages.success(request,
                             "Nova versão salva." if request.user.is_master else "Nova versão salva. Foi usado 1 crédito.")
            if "draft" in result:
                return redirect("publications:edit", uuid=result["draft"])
            return redirect(reverse("ai:studio") + "?imagem=" + str(result["image"]))
        except UploadError as exc:
            form.add_error(None, str(exc))
        except (services.AIUnavailable, OSError, Image.DecompressionBombError, ValueError):
            form.add_error(None, "Não foi possível gerar. Confira o saldo e tente novamente. Nenhum crédito foi descontado.")
    asset = None
    if request.GET.get("imagem"):
        from uuid import UUID

        try:
            asset = get_object_or_404(images(company), uuid=UUID(request.GET["imagem"]))
        except ValueError:
            raise Http404 from None
        form.initial["photo"] = asset.pk
    return render(request, "ai/studio.html", {"form": form, "asset": asset,
                                                "credits": services.credits_left(company, request.user)})
