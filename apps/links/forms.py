import io

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError

from apps.core.widgets import PrivateFileInput

from .models import LinkAd, LinkItem, LinkProfile, LinksSettings, validate_link_slug

MAX_IMAGE = 4 * 1024 * 1024


MAX_GIF_FRAMES = 400


def _encode_gif(frames, durations, loop):
    """Grava o GIF com uma paleta única (montada de vários quadros) e só a diferença entre quadros."""
    rgb = []
    for fr in frames:
        c = fr.convert("RGB")
        c.info = {}
        rgb.append(c)
    sample = rgb[:: max(1, len(rgb) // 8)][:8]
    w, h = rgb[0].size
    montage = Image.new("RGB", (w, h * len(sample)))
    for i, c in enumerate(sample):
        montage.paste(c, (0, i * h))
    palette = montage.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = [c.quantize(palette=palette, dither=Image.Dither.NONE) for c in rgb]
    buf = io.BytesIO()
    pal[0].save(buf, "GIF", save_all=True, append_images=pal[1:], duration=durations, loop=loop,
                disposal=1, optimize=True)
    return buf.getvalue()


def _clean_gif(f, im, size):
    """Mantém a animação do GIF. Se já estiver no tamanho certo, guarda o arquivo original sem mexer;
    se precisar reduzir, recomprime com paleta e, se ainda passar do limite, diminui tamanho e quadros."""
    n = getattr(im, "n_frames", 1)
    if n > MAX_GIF_FRAMES:
        raise forms.ValidationError(f"GIF com quadros demais (máximo {MAX_GIF_FRAMES}).")
    if im.width <= size[0] and im.height <= size[1] and f.size <= MAX_IMAGE:
        f.seek(0)
        return ContentFile(f.read(), name="imagem.gif")
    loop = im.info.get("loop", 0)
    frames, durations = [], []
    for frame in ImageSequence.Iterator(im):
        # Reduz antes de guardar os quadros para limitar o uso de memória.
        fr = frame.convert("RGBA")
        fr.thumbnail(size)
        frames.append(fr)
        durations.append(frame.info.get("duration", im.info.get("duration", 80)) or 80)
    target = size
    for attempt in range(6):
        scaled = []
        for fr in frames:
            c = fr.copy()
            c.thumbnail(target)
            scaled.append(c)
        data = _encode_gif(scaled, durations, loop)
        if len(data) <= MAX_IMAGE:
            return ContentFile(data, name="imagem.gif")
        if attempt % 2 == 0 and len(frames) > 12:  # descarta 1 de cada 2 quadros, mantendo o tempo total
            frames = frames[::2]
            durations = [sum(durations[i:i + 2]) for i in range(0, len(durations), 2)]
        else:
            target = (int(target[0] * 0.8), int(target[1] * 0.8))
    raise forms.ValidationError("Não foi possível reduzir este GIF para até 4 MB. Use um GIF menor ou mais curto.")


def clean_image(f, size):
    """Valida e normaliza a imagem enviada. JPG/PNG viram JPEG sem EXIF; GIF animado continua animado."""
    if not f or not hasattr(f, "size"):
        return f
    if f.size > MAX_IMAGE:
        raise forms.ValidationError("Imagem muito grande (máximo 4 MB).")
    try:
        im = Image.open(f)
        if im.format == "GIF":
            if max(im.size) > 4000:
                raise forms.ValidationError("GIF com dimensões grandes demais.")
            return _clean_gif(f, im, size)
        im = ImageOps.exif_transpose(im).convert("RGB")
    except (UnidentifiedImageError, OSError, EOFError) as exc:
        raise forms.ValidationError("Envie uma imagem JPG, PNG ou GIF válida.") from exc
    im.thumbnail(size)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return ContentFile(buf.getvalue(), name="imagem.jpg")


class SignupForm(forms.Form):
    full_name = forms.CharField(label="Seu nome", max_length=150)
    email = forms.EmailField(label="E-mail")
    password = forms.CharField(label="Senha", widget=forms.PasswordInput, min_length=8)
    slug = forms.CharField(label="Endereço da sua página", max_length=30,
                           help_text="Ex.: social.applanner.com.br/l/seunome")
    accept = forms.BooleanField(label="Li e aceito os Termos de uso e a Política de privacidade")
    website = forms.CharField(required=False, widget=forms.HiddenInput)  # armadilha para robôs

    def clean_email(self):
        email = self.cleaned_data["email"].lower().strip()
        if get_user_model().objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Já existe uma conta com este e-mail. Entre para criar sua página.")
        return email

    def clean_slug(self):
        slug = self.cleaned_data["slug"].lower().strip().lstrip("@")
        validate_link_slug(slug)
        if LinkProfile.objects.filter(slug=slug).exists():
            raise forms.ValidationError("Este endereço já está em uso.")
        return slug

    def clean_password(self):
        pw = self.cleaned_data["password"]
        validate_password(pw)
        return pw

    def clean(self):
        data = super().clean()
        if data.get("website"):
            raise forms.ValidationError("Não foi possível concluir o cadastro.")
        return data


class ClaimForm(forms.Form):
    """Usuário já logado (ex.: cliente do Axion) criando a própria página."""

    slug = SignupForm.base_fields["slug"]
    accept = SignupForm.base_fields["accept"]

    def clean_slug(self):
        return SignupForm.clean_slug(self)


class ProfileForm(forms.ModelForm):
    class Meta:
        model = LinkProfile
        fields = ["title", "bio", "instagram", "avatar", "theme", "button_style", "accent_color", "slug"]
        widgets = {"accent_color": forms.TextInput(attrs={"type": "color"}), "bio": forms.Textarea(attrs={"rows": 2}),
                   "avatar": PrivateFileInput(attrs={"accept": "image/*"})}

    def clean_avatar(self):
        return clean_image(self.cleaned_data.get("avatar"), (512, 512))

    def clean_slug(self):
        slug = self.cleaned_data["slug"].lower().strip()
        validate_link_slug(slug)
        if LinkProfile.objects.filter(slug=slug).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Este endereço já está em uso.")
        return slug


class LinkItemForm(forms.ModelForm):
    class Meta:
        model = LinkItem
        fields = ["label", "url", "icon", "highlight", "image"]
        widgets = {"url": forms.URLInput(attrs={"placeholder": "https://"}),
                   "image": PrivateFileInput(attrs={"accept": "image/*"})}

    def clean_image(self):
        return clean_image(self.cleaned_data.get("image"), (900, 900))

    def clean_url(self):
        url = self.cleaned_data["url"].strip()
        if url and "://" not in url:
            url = "https://" + url
        from .models import validate_web_url

        validate_web_url(url)
        return url


class AdForm(forms.ModelForm):
    class Meta:
        model = LinkAd
        fields = ["name", "title", "text", "image", "url", "cta", "placement", "weight", "active", "starts_at", "ends_at"]
        widgets = {"image": PrivateFileInput(attrs={"accept": "image/*"}),
                   "starts_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "ends_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")}

    def clean_image(self):
        return clean_image(self.cleaned_data.get("image"), (1200, 1200))


class SettingsForm(forms.ModelForm):
    mp_access_token = forms.CharField(label="Access Token do Mercado Pago", required=False,
                                      widget=forms.PasswordInput(render_value=False),
                                      help_text="Deixe em branco para manter o atual. Use as credenciais de produção.")
    mp_webhook_secret = forms.CharField(label="Assinatura secreta do webhook", required=False,
                                        widget=forms.PasswordInput(render_value=False),
                                        help_text="Deixe em branco para manter a atual.")

    class Meta:
        model = LinksSettings
        fields = ["signup_open", "premium_price", "ads_enabled", "ad_every", "show_badge", "grace_days",
                  "mp_access_token", "mp_webhook_secret"]

    def save(self, commit=True):
        obj = super().save(commit=False)
        for f in ("mp_access_token", "mp_webhook_secret"):
            new = self.cleaned_data.get(f)
            setattr(obj, f, new.strip() if new else self.initial.get(f) or getattr(LinksSettings.get(), f))
        if commit:
            obj.save()
        return obj


class MasterProfileForm(forms.ModelForm):
    class Meta:
        model = LinkProfile
        fields = ["plan", "premium_until", "premium_manual", "is_suspended", "suspended_reason"]
        widgets = {"premium_until": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")}
