from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.artificial_intelligence import services
from apps.artificial_intelligence.models import AIProviderConfig, AIUsage
from apps.artificial_intelligence.ollama import ensure_global_provider, pull_model
from apps.artificial_intelligence.providers import AIProviderError, AIResult
from apps.notifications.models import Notification
from apps.notifications.services import notify_company
from apps.publications.models import PublicationStatus as S

from .factories import PASSWORD, make_account, make_company, make_image, make_publication, make_user


@override_settings(OLLAMA_BASE_URL="http://ollama:11434", OLLAMA_MODEL="qwen2.5:3b")
class OllamaTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("ia@e.com", self.company)

    def test_cria_provedor_global(self):
        cfg = ensure_global_provider()
        expected = ("ollama", "http://ollama:11434", "qwen2.5:3b", None)
        self.assertEqual((cfg.provider, cfg.base_url, cfg.model, cfg.company), expected)
        self.assertEqual(ensure_global_provider().pk, cfg.pk)  # idempotente

    def test_fallback_para_ollama_quando_provedor_da_empresa_falha(self):
        AIProviderConfig.objects.create(company=self.company, provider="anthropic", model="modelo-invalido", api_key="x")
        ensure_global_provider()
        calls = []

        def fake_generate(config, system, prompt, max_tokens):
            calls.append(config.provider)
            if config.provider == "anthropic":
                raise AIProviderError("modelo inválido")
            return AIResult("Legenda pronta", 10, 20)

        with mock.patch("apps.artificial_intelligence.services.generate", fake_generate):
            text = services.run(self.company, self.user, "legenda", "tema")
        self.assertEqual(text, "Legenda pronta")
        self.assertEqual(calls, ["anthropic", "ollama"])
        self.assertEqual(AIUsage.objects.filter(success=False).count(), 1)
        self.assertEqual(AIUsage.objects.filter(success=True, provider="ollama").count(), 1)

    def test_pull_idempotente(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"models": [{"name": "qwen2.5:3b"}]}
        resp.raise_for_status = lambda: None
        with mock.patch("httpx.get", return_value=resp):
            self.assertEqual(pull_model(), "ja_instalado")

    @override_settings(OLLAMA_BASE_URL="")
    def test_desativado(self):
        self.assertIsNone(ensure_global_provider())


class ImprovementsTests(TestCase):
    def test_notifica_master_quando_empresa_sem_equipe(self):
        company = make_company()
        master = make_user("m@e.com", is_master=True)
        notify_company(company, "Falha ao publicar", "x", level="error")
        self.assertTrue(Notification.objects.filter(user=master, title="Falha ao publicar").exists())

    def test_aprovacao_em_lote(self):
        company = make_company()
        make_user("ap@e.com", company)
        acc = make_account(company)
        pubs = [make_publication(company, acc, [make_image(company)], status=S.AGUARDANDO_APROVACAO,
                                 scheduled_at=timezone.now() + timedelta(days=1)) for _ in range(3)]
        self.client.post(reverse("accounts:login"), {"email": "ap@e.com", "password": PASSWORD})
        r = self.client.post(reverse("publications:approvals_bulk"),
                             {"ids": [str(p.uuid) for p in pubs[:2]], "decision": "APROVADO"})
        self.assertEqual(r.status_code, 302)
        statuses = sorted(p.__class__.objects.get(pk=p.pk).status for p in pubs)
        self.assertEqual(statuses, [S.AGENDADO, S.AGENDADO, S.AGUARDANDO_APROVACAO])
