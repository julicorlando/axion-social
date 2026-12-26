import re

from django import forms
from django.utils.text import slugify

from apps.core.widgets import PrivateFileInput

from .models import Company, Membership
from .roles import ROLE_CHOICES

HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _only_digits(v):
    return re.sub(r"\D", "", v or "")


def valid_cpf(cpf):
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for i in (9, 10):
        s = sum(int(cpf[n]) * ((i + 1) - n) for n in range(i))
        if int(cpf[i]) != (s * 10 % 11) % 10:
            return False
    return True


def valid_cnpj(cnpj):
    if len(cnpj) != 14 or cnpj == cnpj[0] * 14:
        return False
    w1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    w2 = [6] + w1
    for weights, pos in ((w1, 12), (w2, 13)):
        s = sum(int(cnpj[i]) * weights[i] for i in range(len(weights)))
        d = 11 - s % 11
        if int(cnpj[pos]) != (0 if d >= 10 else d):
            return False
    return True


class CompanyInfoForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = ["trade_name", "legal_name", "document", "email", "phone", "whatsapp", "address", "city",
                  "state", "segment", "website", "responsible_name", "timezone", "require_approval"]

    def clean_document(self):
        doc = _only_digits(self.cleaned_data.get("document"))
        if not doc:
            return ""
        if len(doc) == 11 and valid_cpf(doc):
            return doc
        if len(doc) == 14 and valid_cnpj(doc):
            return doc
        raise forms.ValidationError("CPF ou CNPJ inválido.")

    def clean_timezone(self):
        from zoneinfo import available_timezones

        tz = self.cleaned_data["timezone"]
        if tz not in available_timezones():
            raise forms.ValidationError("Fuso horário inválido.")
        return tz


class LogoInput(PrivateFileInput):
    clear_checkbox_label = "Remover logotipo"


class BrandForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = ["logo", "primary_color", "secondary_color", "accent_color", "dark_color", "light_color",
                  "heading_font", "body_font", "brand_voice", "default_hashtags"]
        widgets = {f: forms.TextInput(attrs={"type": "color"}) for f in
                   ["primary_color", "secondary_color", "accent_color", "dark_color", "light_color"]}
        widgets["logo"] = LogoInput(attrs={"accept": "image/*"})

    def clean(self):
        data = super().clean()
        for f in ["primary_color", "secondary_color", "accent_color", "dark_color", "light_color"]:
            if data.get(f) and not HEX.match(data[f]):
                self.add_error(f, "Use o formato #RRGGBB.")
        logo = data.get("logo")
        if logo and hasattr(logo, "size") and logo.size > 5 * 1024 * 1024:
            self.add_error("logo", "O logotipo deve ter no máximo 5 MB.")
        return data


class MasterCompanyForm(CompanyInfoForm):
    class Meta(CompanyInfoForm.Meta):
        fields = CompanyInfoForm.Meta.fields + ["status", "plan", "due_date"]
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def save(self, commit=True):
        obj = super().save(commit=False)
        if not obj.slug:
            base = slugify(obj.trade_name)[:40] or "empresa"
            slug, i = base, 2
            while Company.objects.filter(slug=slug).exists():
                slug, i = f"{base}-{i}", i + 1
            obj.slug = slug
        if commit:
            obj.save()
        return obj


class InviteForm(forms.Form):
    email = forms.EmailField(label="E-mail")
    role = forms.ChoiceField(label="Papel", choices=ROLE_CHOICES)


class MembershipRoleForm(forms.ModelForm):
    class Meta:
        model = Membership
        fields = ["role", "is_active", "approval_accounts"]
        widgets = {"approval_accounts": forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.social_accounts.models import SocialAccount

        field = self.fields["approval_accounts"]
        field.queryset = SocialAccount.objects.filter(company=self.instance.company).order_by("username")
        field.label_from_instance = lambda a: f"@{a.username}"
        if not field.queryset.exists():
            del self.fields["approval_accounts"]
