from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.companies.models import Company
from apps.social_accounts.models import SocialAccount

from .models import SalesLead


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class PublicSalesTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_lead(self):
        response = self.client.get("/avaliacao/")
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        data = dict(name="Visitante", email="lead@example.com", action="interest")
        self.client.post("/avaliacao/", data)
        self.assertFalse(SalesLead.objects.exists())
        self.client.post("/avaliacao/", dict(data, consent="on"))
        lead = SalesLead.objects.get()
        url = "/master/interessados/"
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(User.objects.create_user("master@example.com", is_master=True, email_verified=True))
        self.assertContains(self.client.get(url), lead.email)
        self.client.post(url, {"lead": lead.pk, "status": "cliente"})
        lead.refresh_from_db()
        self.assertEqual(lead.status, "cliente")

    @patch("apps.core.sales.GraphClient.for_account")
    def test_trial(self, graph):
        company = Company.objects.create(trade_name="Axion", slug="axion")
        SocialAccount.objects.create(pk=1, company=company, username="applannerbr", external_id="1",
                                     access_token="test", status=SocialAccount.STATUS_CONNECTED)
        media = dict(like_count=5, comments_count=1, timestamp=timezone.now().isoformat(), media_type="IMAGE")
        graph.return_value.get.return_value = {
            "business_discovery": dict(username="teste", followers_count=150, media={"data": [media]})}
        data = dict(action="trial", profile="@teste")
        self.client.post("/avaliacao/", data)
        graph.assert_not_called()
        data["agree"] = "on"
        self.assertContains(self.client.post("/avaliacao/", data), "Nota estimada")
        self.assertContains(self.client.post("/avaliacao/", dict(data, profile="novo")), "Limite gratuito")
        graph.assert_called_once()
        self.assertFalse(SalesLead.objects.exists())
