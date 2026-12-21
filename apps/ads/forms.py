from decimal import Decimal

from django import forms

from .models import AdAccount
from .services import BOOST_OBJECTIVES, MAX_BOOST_DAILY, MAX_BOOST_DAYS


class AdAccountForm(forms.ModelForm):
    class Meta:
        model = AdAccount
        fields = ["is_active", "social_account", "page_id"]

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["social_account"].queryset = company.social_accounts.all() if company else AdAccount.objects.none()
        self.fields["social_account"].label_from_instance = lambda a: f"@{a.username}"
        self.fields["page_id"].help_text = "Só se a Meta pedir uma Página ao criar o anúncio."


class BoostForm(forms.Form):
    GENDERS = [("", "Todos"), ("2", "Mulheres"), ("1", "Homens")]

    ad_account = forms.ModelChoiceField(label="Conta de anúncios", queryset=AdAccount.objects.none())
    objective = forms.ChoiceField(label="Objetivo", choices=BOOST_OBJECTIVES)
    daily_budget = forms.DecimalField(label="Orçamento por dia (R$)", min_value=Decimal("6"), max_value=MAX_BOOST_DAILY,
                                      decimal_places=2, initial=Decimal("15"))
    days = forms.IntegerField(label="Duração (dias)", min_value=1, max_value=MAX_BOOST_DAYS, initial=7)
    cities = forms.CharField(label="Cidades", required=False, widget=forms.HiddenInput)
    radius_km = forms.IntegerField(label="Raio ao redor das cidades (km)", min_value=17, max_value=80, initial=17,
                                   help_text="A Meta aceita de 17 a 80 km para cidades.")
    age_min = forms.IntegerField(label="Idade mínima", min_value=18, max_value=65, initial=18)
    age_max = forms.IntegerField(label="Idade máxima", min_value=18, max_value=65, initial=65)
    gender = forms.ChoiceField(label="Gênero", choices=GENDERS, required=False)
    activate = forms.BooleanField(label="Começar a veicular assim que a Meta aprovar", required=False, initial=True)
    confirm = forms.BooleanField(label="Confirmo o investimento máximo mostrado acima")

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = AdAccount.objects.filter(company=company, is_active=True) if company else AdAccount.objects.none()
        self.fields["ad_account"].queryset = qs
        self.fields["ad_account"].label_from_instance = lambda a: f"{a.name} ({a.act_id.replace('act_', '')})"
        if qs.count() == 1:
            self.fields["ad_account"].initial = qs.first().pk

    def clean_cities(self):
        raw = self.cleaned_data.get("cities") or ""
        keys = [k.strip() for k in raw.split(",") if k.strip()]
        if any(not k.isdigit() for k in keys):
            raise forms.ValidationError("Cidade inválida.")
        return keys[:10]

    def clean(self):
        data = super().clean()
        if data.get("age_min") and data.get("age_max") and data["age_min"] > data["age_max"]:
            self.add_error("age_max", "A idade máxima precisa ser maior que a mínima.")
        return data

    @property
    def total(self):
        d = self.cleaned_data if hasattr(self, "cleaned_data") else {}
        return (d.get("daily_budget") or 0) * (d.get("days") or 0)
