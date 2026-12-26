"""Cara da TI: confere se está tudo pronto para o time trabalhar."""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone


def checks(company):
    from apps.artificial_intelligence.services import credits_left, get_providers
    from apps.growth.models import Competitor
    from apps.publications.models import Publication
    from apps.social_accounts.models import SocialAccount

    out = []

    def add(ok, title, detail, fix=""):
        out.append({"ok": ok, "title": title, "detail": detail, "fix": fix})

    accounts = list(SocialAccount.objects.filter(company=company))
    connected = [a for a in accounts if a.status == SocialAccount.STATUS_CONNECTED]
    add(bool(connected), "Instagram conectado",
        ", ".join(f"@{a.username}" for a in connected) or "Nenhuma conta conectada.", "Conecte em Redes sociais.")
    for a in connected:
        exp = getattr(a, "token_expires_at", None)
        if exp and exp < timezone.now() + timedelta(days=10):
            add(False, f"Acesso de @{a.username} vence em breve", f"Vence em {timezone.localtime(exp):%d/%m/%Y}.",
                "Reconecte a conta para renovar.")
    providers = get_providers(company)
    add(bool(providers), "Inteligência artificial",
        ", ".join(p.get_provider_display() for p in providers) or "Nenhum provedor configurado.",
        "Configure em Configurações › Integrações de IA.")
    left = credits_left(company)
    if left is not None:
        add(left > 20, "Créditos de IA do mês", f"{left} restantes.", "Aumente o plano ou o limite.")
    has_openai = any(p.provider == "openai" and p.api_key for p in providers)
    from . import local_ai

    loc = local_ai.status()
    if has_openai:
        add(True, "Narração do Motion", "Voz da OpenAI.")
        add(True, "Legenda automática do Editor", "Transcrição pela OpenAI (Whisper).")
    elif loc["enabled"]:
        add(True, "Narração do Motion", "Voz do próprio servidor (Piper)." + (
            "" if loc["voice_ready"] else " A voz é baixada no primeiro vídeo (~60 MB)."))
        add(True, "Legenda automática do Editor", "Whisper rodando no próprio servidor." + (
            "" if loc["whisper_ready"] else " O modelo é baixado na primeira edição (~500 MB)."))
    else:
        add(True, "Narração do Motion", "Voz neural gratuita (Microsoft Edge).")
        add(False, "Legenda automática do Editor", "Sem transcrição: os vídeos saem sem legenda da fala.",
            "Ative TEAM_LOCAL_AI ou cadastre uma chave da OpenAI.")
    n_comp = Competitor.objects.filter(company=company).count()
    add(n_comp >= 3, "Concorrentes para o Espião", f"{n_comp} cadastrado(s).",
        "Cadastre pelo menos 3 em Central estratégica › Concorrentes.")
    add(bool(getattr(settings, "YOUTUBE_API_KEY", "")), "Espião no YouTube",
        "Ativo." if getattr(settings, "YOUTUBE_API_KEY", "") else "Desligado (opcional).",
        "Defina YOUTUBE_API_KEY no servidor.")
    failed = Publication.objects.filter(company=company, status="FALHOU",
                                        updated_at__gte=timezone.now() - timedelta(days=14)).count()
    add(failed == 0, "Publicações com falha (14 dias)", f"{failed} com falha." if failed else "Nenhuma.",
        "Veja em Publicações › Falhou.")
    try:
        from apps.ads.models import AdsConnection

        conn = AdsConnection.objects.filter(company=company).first()
        add(bool(conn and conn.can_manage), "Tráfego pago",
            "Conta de anúncios conectada." if conn else "Sem conta de anúncios.",
            "Conecte em Tráfego pago › Contas de anúncio.")
    except Exception:  # noqa: BLE001
        pass
    if company.brand_voice or company.logo:
        add(bool(company.logo), "Logo da marca", "Cadastrada." if company.logo else "Sem logo: as artes saem com o nome.",
            "Envie em Minha empresa.")
    return out
