from django import forms

from .models import MediaAsset, MediaFolder, MediaTag


class FolderForm(forms.Form):
    name = forms.CharField(label="Nome da pasta", max_length=100)


class AssetEditForm(forms.ModelForm):
    tags_text = forms.CharField(label="Tags (separadas por vírgula)", required=False)

    class Meta:
        model = MediaAsset
        fields = ["title", "category", "folder", "alt_text"]

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        self.fields["folder"].queryset = MediaFolder.objects.filter(company=company)
        if self.instance.pk:
            self.fields["tags_text"].initial = ", ".join(t.name for t in self.instance.tags.all())

    def save(self, commit=True):
        obj = super().save(commit)
        names = {t.strip().lower()[:50] for t in self.cleaned_data.get("tags_text", "").split(",") if t.strip()}
        tags = [MediaTag.objects.get_or_create(company=self.company, name=n)[0] for n in names]
        obj.tags.set(tags)
        return obj
