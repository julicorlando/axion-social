from django import forms

from .models import Campaign, ContentIdea


class CampaignForm(forms.ModelForm):
    class Meta:
        model = Campaign
        fields = ["name", "objective", "target_audience", "start_date", "end_date", "status", "color", "hashtags"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "color": forms.TextInput(attrs={"type": "color"}),
            "objective": forms.Textarea(attrs={"rows": 3}),
            "target_audience": forms.Textarea(attrs={"rows": 2}),
            "hashtags": forms.Textarea(attrs={"rows": 2}),
        }

    def clean(self):
        d = super().clean()
        if d.get("start_date") and d.get("end_date") and d["end_date"] < d["start_date"]:
            self.add_error("end_date", "O término deve ser após o início.")
        return d


class IdeaForm(forms.ModelForm):
    class Meta:
        model = ContentIdea
        fields = ["title", "description", "format_hint", "campaign"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, company=None, **kw):
        super().__init__(*a, **kw)
        from .models import Campaign as C

        self.fields["campaign"].queryset = C.objects.filter(company=company)
