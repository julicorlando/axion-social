"""Publica a versão 1.0 dos textos jurídicos (substitui os rascunhos; textos já revisados não são tocados)."""
from django.db import migrations

from apps.system_settings import legal_defaults

PAGES = {
    "privacidade": ("Política de Privacidade", legal_defaults.PRIVACY),
    "termos": ("Termos de Uso", legal_defaults.TERMS),
    "exclusao-de-dados": ("Exclusão de dados", legal_defaults.DELETION),
}


def publicar(apps, schema_editor):
    LegalPage = apps.get_model("system_settings", "LegalPage")
    for slug, (title, content) in PAGES.items():
        page = LegalPage.objects.filter(slug=slug).first()
        if page is None:
            LegalPage.objects.create(slug=slug, title=title, content=content, is_draft=False)
        elif page.is_draft:
            page.title, page.content, page.is_draft = title, content, False
            page.save(update_fields=["title", "content", "is_draft", "updated_at"])


class Migration(migrations.Migration):
    dependencies = [("system_settings", "0001_initial")]
    operations = [migrations.RunPython(publicar, migrations.RunPython.noop)]
