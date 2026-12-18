from django import forms

from apps.media_library.models import MediaAsset

from .models import RepostSettings


class RepostSettingsForm(forms.ModelForm):
    class Meta:
        model = RepostSettings
        fields = ["active", "auto_request", "auto_create", "request_text", "thanks_text", "declined_text",
                  "credit_text", "frame", "logo", "text_color", "accent_color"]
        widgets = {"request_text": forms.Textarea(attrs={"rows": 3}), "thanks_text": forms.Textarea(attrs={"rows": 2}),
                   "declined_text": forms.Textarea(attrs={"rows": 2}),
                   "text_color": forms.TextInput(attrs={"type": "color"}),
                   "accent_color": forms.TextInput(attrs={"type": "color"})}

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        images = MediaAsset.objects.filter(company=company, kind=MediaAsset.KIND_IMAGE, deleted_at__isnull=True)
        self.fields["frame"].queryset = images.filter(height__gte=1200)
        self.fields["logo"].queryset = images
        for name in ("frame", "logo"):
            self.fields[name].label_from_instance = lambda a: f"{a} ({a.width}×{a.height})"

    def clean_request_text(self):
        text = self.cleaned_data["request_text"]
        if len(text) > 900:
            raise forms.ValidationError("Use no máximo 900 caracteres.")
        return text
