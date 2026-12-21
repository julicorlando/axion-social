import re
from datetime import datetime
from zoneinfo import ZoneInfo, available_timezones

from django import forms

from apps.accounts.models import User
from apps.campaigns.models import Campaign
from apps.social_accounts.models import SocialAccount

from .models import Publication


class PublicationForm(forms.ModelForm):
    date = forms.DateField(label="Data", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    time = forms.TimeField(label="Hora", required=False, widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    media_ids = forms.CharField(required=False, widget=forms.HiddenInput)
    cover_id = forms.CharField(required=False, widget=forms.HiddenInput)
    collaborators_text = forms.CharField(
        label="Collab: convidar como coautor", required=False, max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "@cliente, @parceira (até 3)"}),
        help_text="O post aparece também no perfil de quem aceitar o convite.")
    user_tags_text = forms.CharField(
        label="Marcar pessoas", required=False, max_length=600,
        widget=forms.TextInput(attrs={"placeholder": "@cliente1 @cliente2"}))
    thumb_offset = forms.DecimalField(label="Capa: segundo do vídeo", required=False, min_value=0, max_value=900,
                                      decimal_places=1, help_text="Ex.: 2,5 usa o quadro aos 2,5 s como capa.")

    class Meta:
        model = Publication
        fields = ["social_account", "campaign", "title", "post_type", "caption", "hashtags", "first_comment",
                  "alt_text", "timezone", "responsible", "internal_notes", "is_ai_generated", "trial_strategy",
                  "audio_name", "comments_enabled"]
        widgets = {
            "caption": forms.Textarea(attrs={"rows": 7, "maxlength": 2200}),
            "hashtags": forms.Textarea(attrs={"rows": 2}),
            "first_comment": forms.Textarea(attrs={"rows": 2}),
            "internal_notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        self.fields["social_account"].queryset = SocialAccount.objects.filter(company=company)
        self.fields["social_account"].required = False
        self.fields["campaign"].queryset = Campaign.objects.filter(company=company)
        self.fields["responsible"].queryset = User.objects.filter(memberships__company=company,
                                                                  memberships__is_active=True).distinct()
        if not self.instance.pk:
            self.fields["timezone"].initial = company.timezone
        local = self.instance.local_scheduled() if self.instance.pk else None
        if local:
            self.fields["date"].initial = local.date()
            self.fields["time"].initial = local.time().replace(second=0, microsecond=0)
        if self.instance.pk:
            self.fields["collaborators_text"].initial = " ".join(f"@{u}" for u in self.instance.collaborators or [])
            self.fields["user_tags_text"].initial = " ".join(f"@{t.get('username')}" for t in self.instance.user_tags or [])
            if self.instance.thumb_offset_ms is not None:
                self.fields["thumb_offset"].initial = self.instance.thumb_offset_ms / 1000
            self.fields["media_ids"].initial = ",".join(
                str(i.asset_id) for i in self.instance.media_items.order_by("position"))

    def clean_timezone(self):
        tz = self.cleaned_data["timezone"]
        if tz not in available_timezones():
            raise forms.ValidationError("Fuso horário inválido.")
        return tz

    @staticmethod
    def _usernames(raw):
        out = []
        for part in re.split(r"[\s,;]+", raw or ""):
            u = part.strip().lstrip("@").lower()
            if u and u not in out:
                out.append(u)
        return out

    def clean_collaborators_text(self):
        users = self._usernames(self.cleaned_data.get("collaborators_text"))
        if len(users) > 3:
            raise forms.ValidationError("No máximo 3 colaboradores.")
        return users

    def clean_user_tags_text(self):
        return self._usernames(self.cleaned_data.get("user_tags_text"))[:20]

    def save(self, commit=True):
        pub = super().save(commit=False)
        pub.collaborators = self.cleaned_data.get("collaborators_text") or []
        old = {t.get("username"): t for t in (self.instance.user_tags or [])}
        pub.user_tags = [old.get(u, {"username": u}) for u in self.cleaned_data.get("user_tags_text") or []]
        off = self.cleaned_data.get("thumb_offset")
        pub.thumb_offset_ms = int(off * 1000) if off is not None else None
        if commit:
            pub.save()
        return pub

    def clean_media_ids(self):
        raw = self.cleaned_data.get("media_ids", "")
        ids = []
        for part in raw.split(","):
            part = part.strip()
            if part.isdigit() and int(part) not in ids:
                ids.append(int(part))
        return ids[:10]

    def scheduled_datetime(self):
        d, t = self.cleaned_data.get("date"), self.cleaned_data.get("time")
        if not d or not t:
            return None
        tz = ZoneInfo(self.cleaned_data.get("timezone") or self.company.timezone)
        return datetime.combine(d, t).replace(tzinfo=tz).astimezone(ZoneInfo("UTC"))
