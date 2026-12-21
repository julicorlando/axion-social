"""Privacidade v1.1: inclui o registro das avaliações gratuitas de perfil (sem apagar edições feitas no painel)."""
from django.db import migrations

ADD = [
    ("- **Cliques no Axion Links e no Link na bio:** contagem de cliques, data e hora, de forma agregada.",
     "\n- **Avaliação gratuita de perfil (página inicial):** o @ do perfil profissional consultado, o resultado da "
     "avaliação (nota, seguidores e engajamento, dados públicos fornecidos pela Meta), data e hora, tipo de "
     "dispositivo e identificadores protegidos (hash) do navegador e da rede.", "after"),
    ("- Repostar conteúdo de clientes",
     "- Registrar as avaliações gratuitas de perfil feitas na página inicial e oferecer os serviços da Axion aos "
     "perfis profissionais consultados — **legítimo interesse** (art. 7º, IX), com dados públicos de perfis "
     "comerciais. Quem quiser não receber contato pode pedir pelo canal de privacidade.\n", "before"),
    ("- **Registros de acesso:** 6 meses (Marco Civil, art. 15), ou mais se houver ordem judicial.",
     "\n- **Avaliações gratuitas de perfil:** 12 meses.", "after"),
]


def atualizar(apps, schema_editor):
    LegalPage = apps.get_model("system_settings", "LegalPage")
    page = LegalPage.objects.filter(slug="privacidade").first()
    if page is None or "Avaliação gratuita de perfil" in page.content:
        return
    text = page.content
    for anchor, extra, where in ADD:
        if anchor in text:
            text = text.replace(anchor, anchor + extra if where == "after" else extra + anchor, 1)
    text = text.replace("Versão 1.0 · vigente desde 21/12/2026", "Versão 1.1 · vigente desde 21/12/2026", 1)
    page.content = text
    page.save(update_fields=["content", "updated_at"])


class Migration(migrations.Migration):
    dependencies = [("system_settings", "0002_textos_juridicos_v1")]
    operations = [migrations.RunPython(atualizar, migrations.RunPython.noop)]
