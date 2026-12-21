from django import forms

from .models import AutoReplyRule, CommentModeration


class AutoReplyRuleForm(forms.ModelForm):
    class Meta:
        model = AutoReplyRule
        fields = ["name", "trigger", "match", "keywords", "media_id", "dm_text", "public_reply", "active"]
        widgets = {"dm_text": forms.Textarea(attrs={"rows": 4}), "public_reply": forms.TextInput()}

    def clean(self):
        data = super().clean()
        if data.get("match") != AutoReplyRule.MATCH_ANY and not data.get("keywords", "").strip():
            self.add_error("keywords", "Informe ao menos uma palavra-chave.")
        return data


class CommentModerationForm(forms.ModelForm):
    class Meta:
        model = CommentModeration
        fields = ["active", "blocked_words", "hide_links", "hide_phones", "hide_mentions_spam", "notify"]
        widgets = {"blocked_words": forms.Textarea(
            attrs={"rows": 6, "placeholder": "golpe\nsiga @perfilfalso\ncompre seguidores"})}
