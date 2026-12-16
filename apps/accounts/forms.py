from django import forms
from django.contrib.auth import password_validation

from .models import User

INPUT = "input"


class LoginForm(forms.Form):
    email = forms.EmailField(label="E-mail", widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}))
    password = forms.CharField(label="Senha", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    remember = forms.BooleanField(label="Manter conectado", required=False)


class TOTPForm(forms.Form):
    code = forms.CharField(label="Código de verificação", max_length=6, min_length=6,
                           widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code",
                                                         "autofocus": True}))


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name", "phone", "theme"]


class AcceptInvitationForm(forms.Form):
    full_name = forms.CharField(label="Nome completo", max_length=150)
    password1 = forms.CharField(label="Senha", widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirme a senha", widget=forms.PasswordInput)

    def __init__(self, *args, email=None, **kwargs):
        self.email = email
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        if data.get("password1") != data.get("password2"):
            raise forms.ValidationError("As senhas não conferem.")
        if data.get("password1"):
            password_validation.validate_password(data["password1"], User(email=self.email or ""))
        return data
