from django import forms

from .models import BioLink, BioPage, IntegrationSettings, ReportSettings


class BioPageForm(forms.ModelForm):
    class Meta:
        model = BioPage
        fields = ["title", "subtitle", "slug", "button_color", "background", "active"]
        widgets = {"button_color": forms.TextInput(attrs={"type": "color"})}


class BioLinkForm(forms.ModelForm):
    class Meta:
        model = BioLink
        fields = ["label", "url", "icon", "highlight"]
        widgets = {"icon": forms.Select(choices=[
            ("link", "Link"), ("calendar-check", "Agendamento"), ("message-circle", "WhatsApp"),
            ("globe", "Site"), ("shopping-bag", "Loja"), ("map-pin", "Endereço"), ("star", "Destaque"),
            ("play", "Vídeo"), ("gift", "Promoção"), ("instagram", "Instagram")])}


class ReportSettingsForm(forms.ModelForm):
    class Meta:
        model = ReportSettings
        fields = ["recipients", "active"]
        widgets = {"recipients": forms.Textarea(attrs={"rows": 3, "placeholder": "cliente@empresa.com.br"})}


class IntegrationSettingsForm(forms.ModelForm):
    class Meta:
        model = IntegrationSettings
        fields = ["niche", "cta_detail", "auto_submit"]


class PlanForm(forms.Form):
    goal = forms.CharField(label="Objetivo do mês", widget=forms.Textarea(attrs={"rows": 3}), max_length=600,
                           help_text="Ex.: atrair barbearias para testar o ApPlanner grátis por 7 dias.")
    per_week = forms.TypedChoiceField(label="Publicações por semana", coerce=int, initial=3,
                                      choices=[(i, str(i)) for i in range(1, 8)])
    niche = forms.ChoiceField(label="Estilo das artes", choices=IntegrationSettings._meta.get_field("niche").choices)


class ReelForm(forms.Form):
    asset = forms.IntegerField(widget=forms.HiddenInput)
    start = forms.FloatField(label="Início (s)", min_value=0, initial=0)
    end = forms.FloatField(label="Fim (s)", min_value=0, required=False)
    title = forms.CharField(label="Título na tela", max_length=90, required=False)
    subtitles = forms.CharField(label="Legendas na tela", required=False, widget=forms.Textarea(attrs={
        "rows": 4, "placeholder": "0-3 | Cansado de agenda no papel?\n3-6 | Seus clientes marcam sozinhos"}),
        help_text="Uma por linha: início-fim | texto (segundos do trecho editado).")
    cover_at = forms.FloatField(label="Capa no segundo", min_value=0, required=False, initial=1)

    def clean_subtitles(self):
        out = []
        for line in self.cleaned_data["subtitles"].splitlines():
            if "|" not in line:
                continue
            span, text = line.split("|", 1)
            try:
                a, b = (float(x.strip().replace(",", ".")) for x in span.split("-", 1))
            except ValueError as exc:
                raise forms.ValidationError(f"Linha inválida: {line.strip()}") from exc
            out.append((a, b, text.strip()))
        return out
