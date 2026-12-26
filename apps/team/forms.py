from django import forms

from apps.social_accounts.models import SocialAccount

from .models import BusinessBrief, CampaignLead, TeamCampaign

PH = {
    "sells": "Ex.: roupa feminina, do P ao GG; o que mais sai são vestidos de festa",
    "buyers": "Ex.: mulheres de 25 a 45 anos, compram na loja e pelo WhatsApp depois de ver o Reels",
    "assets": "Ex.: fotos do provador, vídeos de clientes, promoção de 3 peças",
    "voice_words": 'Ex.: "amiga", "arrasou", "chega mais"',
    "forbidden": "Ex.: prometer resultado, falar preço no vídeo, gíria pesada, nome de concorrente",
}


class BriefForm(forms.ModelForm):
    class Meta:
        model = BusinessBrief
        fields = ["sells", "buyers", "assets", "voice_tone", "voice_rhythm", "voice_words", "forbidden", "auto_drafts"]
        widgets = {
            "sells": forms.Textarea(attrs={"rows": 3, "placeholder": PH["sells"]}),
            "buyers": forms.Textarea(attrs={"rows": 3, "placeholder": PH["buyers"]}),
            "assets": forms.Textarea(attrs={"rows": 3, "placeholder": PH["assets"]}),
            "voice_tone": forms.TextInput(attrs={"placeholder": "Ex.: direto e simpático"}),
            "voice_rhythm": forms.TextInput(attrs={"placeholder": "Ex.: leve, sem enrolar"}),
            "voice_words": forms.Textarea(attrs={"rows": 2, "placeholder": PH["voice_words"]}),
            "forbidden": forms.Textarea(attrs={"rows": 3, "placeholder": PH["forbidden"]}),
        }


class CampaignForm(forms.ModelForm):
    class Meta:
        model = TeamCampaign
        fields = ["title", "goal", "social_account"]
        widgets = {"goal": forms.Textarea(attrs={"rows": 3, "placeholder": "Ex.: vender o combo de Natal até dia 24"}),
                   "title": forms.TextInput(attrs={"placeholder": "Ex.: Natal 2026"})}

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = SocialAccount.objects.filter(company=company) if company else SocialAccount.objects.none()
        self.fields["social_account"].queryset = qs
        self.fields["social_account"].label = "Instagram"
        self.fields["social_account"].label_from_instance = lambda a: f"@{a.username}"
        self.fields["social_account"].required = False
        if qs.count() == 1:
            self.fields["social_account"].initial = qs.first().pk


class TextsForm(forms.Form):
    scenes = forms.CharField(label="Roteiro (uma cena por linha: texto na tela | narração)",
                             widget=forms.Textarea(attrs={"rows": 8}), required=False)
    caption = forms.CharField(label="Legenda", widget=forms.Textarea(attrs={"rows": 4}), required=False,
                              max_length=2000)
    hashtags = forms.CharField(label="Hashtags", required=False, max_length=500)
    slides = forms.CharField(label="Carrossel (um slide por linha: título | texto)",
                             widget=forms.Textarea(attrs={"rows": 7}), required=False)

    @staticmethod
    def initial_from(texts):
        return {
            "scenes": "\n".join(f"{s.get('tela', '')} | {s.get('narracao', '')}" for s in texts.get("roteiro", [])),
            "caption": texts.get("legenda", ""), "hashtags": texts.get("hashtags", ""),
            "slides": "\n".join(f"{s.get('titulo', '')} | {s.get('texto', '')}" for s in texts.get("carrossel", [])),
        }

    @staticmethod
    def _pairs(raw, a, b):
        out = []
        for line in (raw or "").splitlines():
            if not line.strip():
                continue
            left, _, right = line.partition("|")
            out.append({a: left.strip(), b: right.strip()})
        return out

    def apply(self, texts):
        d = self.cleaned_data
        texts = dict(texts)
        scenes = self._pairs(d["scenes"], "tela", "narracao")
        if scenes:
            texts["roteiro"] = scenes[:10]
        slides = self._pairs(d["slides"], "titulo", "texto")
        if slides:
            texts["carrossel"] = slides[:10]
        texts["legenda"], texts["hashtags"] = d["caption"], d["hashtags"]
        return texts


class LeadForm(forms.ModelForm):
    website = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))
    accept = forms.BooleanField(label="Autorizo o contato por WhatsApp ou e-mail sobre esta oferta.")

    class Meta:
        model = CampaignLead
        fields = ["name", "phone", "email", "message"]
        widgets = {"message": forms.Textarea(attrs={"rows": 3, "placeholder": "Conte o que você procura (opcional)"}),
                   "name": forms.TextInput(attrs={"autocomplete": "name"}),
                   "phone": forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel",
                                                   "placeholder": "(81) 99999-9999"})}

    def clean_phone(self):
        import re

        digits = re.sub(r"\D", "", self.cleaned_data["phone"])
        if not 10 <= len(digits) <= 13:
            raise forms.ValidationError("Informe um WhatsApp com DDD.")
        return self.cleaned_data["phone"].strip()
