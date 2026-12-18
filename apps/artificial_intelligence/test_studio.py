import io
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.companies.models import Company, Membership
from apps.companies.roles import ADMIN
from apps.media_library.models import MediaAsset
from apps.publications.models import Publication
from apps.subscriptions.models import Plan

from . import services
from .models import AIProviderConfig, AIUsage, CreditLimit
from .providers import AIResult


class StudioTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("studio@example.org")
        plan = Plan.objects.create(name="Teste", ai_monthly_credits=2)
        self.company = Company.objects.create(slug="studio", trade_name="Studio", plan=plan)
        Membership.objects.create(user=self.user, company=self.company, role=ADMIN)
        AIProviderConfig.objects.create(company=self.company, provider="ollama", model="modelo-oculto")
        self.client.force_login(self.user)
        self.url = reverse("ai:studio")
        self.data = {"mode": "image", "brief": "Convite", "size": "square", "effect": "auto"}

    @patch("apps.artificial_intelligence.services.generate")
    def test_create_edit_and_quota(self, generate):
        generate.return_value = AIResult('{"titulo":"Olá Brasil","legenda":"Confira hoje","forma":"ondas"}')
        hub = self.client.get(reverse("ai:hub"))
        self.assertNotContains(hub, "modelo-oculto")
        self.assertNotContains(hub, "Ollama")
        with tempfile.TemporaryDirectory() as directory, self.settings(MEDIA_ROOT=directory):
            response = self.client.post(self.url, self.data)
            self.assertEqual(response.status_code, 302)
            self.assertContains(self.client.get(response.url), "Imagem salva")
            asset = MediaAsset.objects.get(company=self.company)
            self.assertEqual(asset.width, 1080)
            source = Publication.objects.create(company=self.company, title="Post", caption="Antiga")
            result = self.client.post(self.url, self.data | {"mode": "post", "source": source.pk, "photo": asset.pk})
            self.assertEqual(result.status_code, 302)
            draft = Publication.objects.exclude(pk=source.pk).get()
            self.assertEqual(draft.status, "RASCUNHO")
            self.assertEqual(draft.caption, "Confira hoje")
            self.assertNotEqual(draft.media_items.get().asset_id, asset.pk)
            self.client.post(self.url, self.data)
            self.assertEqual(generate.call_count, 2)
            self.assertEqual(AIUsage.objects.filter(success=True).count(), 2)

    @patch("apps.artificial_intelligence.services.generate")
    def test_isolation_and_failure(self, generate):
        other = Company.objects.create(slug="outra", trade_name="Outra")
        post = Publication.objects.create(company=other, title="Privado")
        self.client.post(self.url, self.data | {"source": post.pk})
        generate.assert_not_called()
        generate.return_value = AIResult('{"titulo":"Sem legenda"}')
        buffer = io.BytesIO()
        Image.new("RGB", (80, 80)).save(buffer, "PNG")
        photo = SimpleUploadedFile("foto.png", buffer.getvalue(), content_type="image/png")
        self.client.post(self.url, self.data | {"upload": photo, "mode": "post"})
        self.assertFalse(AIUsage.objects.filter(success=True).exists())

    @patch("apps.artificial_intelligence.services.generate")
    def test_limits(self, generate):
        generate.return_value = AIResult("Teste")
        master = User.objects.create_user("masterstudio@example.org", is_master=True)
        member = self.user.memberships.get()
        url = reverse("ai:quota", args=[member.pk])
        self.assertEqual(self.client.post(url, {"monthly": 5}).status_code, 403)
        self.client.force_login(master)
        self.assertContains(self.client.get(reverse("ai:hub")), "Créditos ilimitados")
        self.assertContains(self.client.get(reverse("companies:master_users")), "Salvar limite")
        self.client.post(url, {"monthly": 1})
        self.assertEqual(services.credits_left(self.company, self.user), 1)
        services.run(self.company, self.user, "imagem", "teste")
        with self.assertRaises(services.AIUnavailable):
            services.run(self.company, self.user, "post", "teste")
        for _ in range(3):
            services.run(self.company, master, "post", "teste")
        self.assertEqual(services.credits_left(self.company), 1)
        self.assertIsNone(services.credits_left(self.company, master))
        self.client.post(url, {"monthly": 0})
        self.assertEqual(CreditLimit.objects.get().monthly, 0)
        self.client.post(url, {"monthly": ""})
        self.assertEqual(services.credits_left(self.company, self.user), 1)
        services.run(self.company, self.user, "imagem", "teste")
        self.assertEqual(services.credits_left(self.company), 0)
        services.run(self.company, master, "post", "teste")
