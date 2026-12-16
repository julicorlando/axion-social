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

    class Meta:
        model = Publication
        fields = ["social_account", "campaign", "title", "post_type", "caption", "hashtags", "first_comment",
                  "alt_text", "timezone", "responsible", "internal_notes", "is_ai_generated"]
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
            self.fields["media_ids"].initial = ",".join(
                str(i.asset_id) for i in self.instance.media_items.order_by("position"))

    def clean_timezone(self):
        tz = self.cleaned_data["timezone"]
        if tz not in available_timezones():
            raise forms.ValidationError("Fuso horário inválido.")
        return tz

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
