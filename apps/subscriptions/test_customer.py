from datetime import date
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.companies.models import Company, Membership
from apps.companies.roles import ADMIN, CLIENT
from apps.links.models import LinkProfile

from . import billing, pix
from .models import BillingDetails, Invoice, LinkPause, PixCharge, Plan, SocialPause, Subscription


class CustomerTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("owner@example.org", "abc-test-49", full_name="Dona")
        self.company = Company.objects.create(trade_name="Teste", slug="cliente")
        self.member = Membership.objects.create(user=self.u, role=CLIENT, company=self.company)
        self.profile = LinkProfile.objects.create(user=self.u, slug="democliente", title="Bio")
        self.client.force_login(self.u)
        self.sub = Subscription.objects.create(company=self.company, plan=Plan.objects.create(name="Plano"),
                                               price=50, started_at=date.today(), current_period_end=date.today())
        self.inv = Invoice.objects.create(subscription=self.sub, amount=50, due_date=date.today())

    def change(self, product, action, password="abc-test-49"):
        return self.client.post(reverse("accounts:change_access", args=[product]),
                                {"password": password, "action": action, "confirm": "EXCLUIR"})

    def test_links(self):
        self.assertContains(self.client.get(reverse("accounts:manage")), "Excluir conta do Axion Links")
        self.change("links", "pause")
        self.assertTrue(LinkPause.objects.exists())
        self.assertEqual(self.client.get(reverse("links:public", args=[self.profile.slug])).status_code, 404)
        self.change("links", "resume")
        self.assertFalse(LinkPause.objects.exists())
        self.change("links", "delete", "errada")
        self.profile.refresh_from_db()
        self.change("links", "delete")
        self.assertFalse(LinkProfile.objects.exists())
        self.member.refresh_from_db()
        self.change("social", "delete")
        self.assertFalse(User.objects.filter(pk=self.u.pk).exists())

    def test_social(self):
        self.change("social", "pause")
        self.assertTrue(SocialPause.objects.exists())
        self.client.force_login(self.u)
        self.change("social", "resume")
        self.assertFalse(SocialPause.objects.exists())
        self.change("social", "delete")
        self.assertFalse(Membership.objects.filter(user=self.u).exists())
        self.profile.refresh_from_db()
        self.inv.refresh_from_db()

    def test_admin(self):
        self.member.role = ADMIN
        self.member.save()
        self.change("social", "delete")
        self.member.refresh_from_db()

    def test_manual(self):
        self.client.force_login(User.objects.create_user("financeiro@example.org", is_master=True))
        url = reverse("subscriptions:finance")
        self.assertContains(self.client.get(url), "Nova fatura")
        self.client.post(url, {"subscription": self.sub.pk, "amount": "30", "status": "ABERTA",
                               "due_date": date.today().isoformat(), "reference": "dezembro",
                               "boleto": SimpleUploadedFile("a.pdf", b"%PDF-1.4\\n%%EOF")})
        inv = Invoice.objects.get(reference="dezembro")
        self.assertTrue(inv.billing.boleto)
        self.client.post(reverse("subscriptions:invoice_paid", args=[inv.pk]))
        inv.refresh_from_db()
        self.assertEqual(inv.status, "PAGA")
        self.assertEqual(inv.billing.method, "Manual")
        self.assertEqual(self.client.get(reverse("subscriptions:download", args=[inv.pk])).status_code, 404)

    def test_pdf(self):
        url = reverse("subscriptions:upload", args=[self.inv.pk])
        self.assertEqual(self.client.post(url).status_code, 403)
        master = User.objects.create_user("master@example.org", is_master=True)
        self.client.force_login(master)
        self.client.post(url, {"boleto": SimpleUploadedFile("fake.pdf", b"html")})
        self.assertFalse(BillingDetails.objects.exists())
        content = b"%PDF-1.4\n%%EOF"
        self.client.post(url, {"boleto": SimpleUploadedFile("boleto.pdf", content)})
        self.client.force_login(self.u)
        self.assertContains(self.client.get(reverse("subscriptions:bills")), "Baixar boleto")
        url = reverse("subscriptions:download", args=[self.inv.pk])
        self.assertEqual(self.client.get(url).content, content)
        other = Company.objects.create(trade_name="Outra", slug="outra")
        self.sub.company = other
        self.sub.save()
        self.assertEqual(self.client.get(url).status_code, 404)

    @override_settings(SITE_URL="https://example.org")
    @patch("apps.subscriptions.billing.ready", return_value=True)
    @patch("apps.subscriptions.billing.mp._req")
    def test_checkout(self, api, ready):
        api.return_value = {"init_point": "https://www.mercadopago.com.br/checkout/test"}
        url = reverse("subscriptions:checkout", args=[self.inv.pk])
        self.assertEqual(self.client.post(url, {"amount": "1"}).status_code, 302)
        self.assertEqual(api.call_args.kwargs["json"]["items"][0]["unit_price"], 50)
        self.client.post(url)
        self.assertEqual(api.call_count, 1)
        data = dict(status="approved", currency_id="BRL", transaction_amount=50, id=234,
                    external_reference=billing.reference(self.inv))
        for invalid in ({"status": "pending"}, {"transaction_amount": 1}, {"external_reference": "other"},
                        {"currency_id": "USD"}):
            self.assertFalse(billing.settle(self.inv.pk, payment=data | invalid))
        hook = reverse("subscriptions:mp_hook") + "?type=payment&data.id=234"
        api.return_value = data
        with patch.object(billing.mp, "valid_signature", return_value=False):
            self.assertEqual(self.client.post(hook).status_code, 401)
        with patch.object(billing.mp, "valid_signature", return_value=True):
            self.assertEqual(self.client.post(hook).status_code, 200)
        self.assertFalse(billing.settle(self.inv.pk, payment=data))
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.status, "PAGA")

    def test_public(self):
        self.client.logout()
        page = self.client.get("/")
        self.assertContains(page, "Exclusão de dados")
        self.assertNotContains(page, "Minhas faturas")
        self.assertNotContains(page, "Desativar ou excluir conta")

    @patch("apps.subscriptions.billing.ready", return_value=True)
    @patch("apps.subscriptions.billing.mp._req")
    def test_pix(self, api, ready):
        for pk, target in [(self.inv.pk, "invoice_pix"), (None, "links_pix")]:
            pid = "880" if pk else "990"
            api.return_value = {"id": pid, "status": "pending",
                                "point_of_interaction": {"transaction_data": {"qr_code": "000201TESTE"}}}
            url = reverse("subscriptions:" + target, args=[pk] if pk else [])
            resp = self.client.post(url)
            self.assertEqual(resp.status_code, 302)
            charge = PixCharge.objects.get(payment_id=pid)
            self.assertEqual(api.call_args.kwargs["headers"]["X-Idempotency-Key"], str(charge.key))
            self.assertContains(self.client.get(resp.url), "000201TESTE")
            qr = reverse("subscriptions:pix_qr", args=[charge.key])
            self.assertEqual(self.client.get(qr)["Content-Type"], "image/png")
            self.assertEqual(self.client.post(url).url, resp.url)
            payment = {"id": pid, "status": "approved", "currency_id": "BRL", "payment_method_id": "pix",
                       "transaction_amount": charge.amount, "external_reference": f"axion-pix:{charge.key}"}
            self.assertFalse(pix.confirm(payment | {"transaction_amount": 1}))
            self.assertFalse(pix.confirm(payment | {"external_reference": "axion-pix:other"}))
            self.assertTrue(pix.confirm(payment))
            self.assertFalse(pix.confirm(payment))
            self.assertEqual(self.client.get(qr).status_code, 404)
        self.assertEqual(api.call_count, 2)
        self.profile.refresh_from_db()
        self.inv.refresh_from_db()
        self.assertTrue(self.profile.is_premium)
        self.assertEqual(self.inv.status, "PAGA")
