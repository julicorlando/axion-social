from datetime import date
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.companies.models import Company, CompanyDeletionRecord, Membership
from apps.media_library.models import MediaAsset
from apps.publications.models import Publication
from apps.social_accounts.models import SocialAccount

from .factories import make_account, make_company, make_image, make_publication, make_user


class ExclusaoEmpresaTests(TestCase):
    def setUp(self):
        self.company = make_company(slug="salao")
        self.company.document = "63358036000161"
        self.company.save()
        self.admin = make_user("admin@e.com", self.company)
        self.account = make_account(self.company)
        img = make_image(self.company)
        make_publication(self.company, self.account, [img])
        self.other = make_company(slug="outra")
        self.shared = make_user("shared@e.com", self.company, role="SOCIAL_MEDIA")
        Membership.objects.create(user=self.shared, company=self.other, role="SOCIAL_MEDIA")
        self.client.force_login(self.admin)

    def _post(self, url, **extra):
        data = {"name": str(self.company), "confirm": "EXCLUIR", **extra}
        with mock.patch("apps.instagram.client.request", return_value={}):
            return self.client.post(url, data)

    def test_confirmacao_obrigatoria(self):
        r = self.client.post(reverse("companies:delete_mine"), {"name": "errado", "confirm": "EXCLUIR"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Company.objects.filter(pk=self.company.pk).exists())

    def test_admin_exclui_tudo(self):
        self.assertContains(self.client.get(reverse("companies:delete_mine")), "definitiva")
        pk = self.company.pk
        with self.captureOnCommitCallbacks(execute=True):
            r = self._post(reverse("companies:delete_mine"))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Company.objects.filter(pk=pk).exists())
        self.assertFalse(SocialAccount.objects.filter(company_id=pk).exists())
        self.assertFalse(Publication.objects.filter(company_id=pk).exists())
        self.assertFalse(MediaAsset.objects.filter(company_id=pk).exists())
        self.assertFalse(User.objects.filter(email="admin@e.com").exists())  # só pertencia a esta empresa
        self.assertTrue(User.objects.filter(email="shared@e.com").exists())  # também está em outra empresa
        rec = CompanyDeletionRecord.objects.get()
        self.assertEqual(rec.document, "63358036000161")
        self.assertEqual(rec.counts["publicacoes"], 1)

    def test_nao_admin_nao_exclui(self):
        self.client.force_login(make_user("sm@e.com", self.company, role="SOCIAL_MEDIA"))
        self.assertEqual(self.client.get(reverse("companies:delete_mine")).status_code, 403)

    def test_master_exclui(self):
        master = make_user("m@e.com", is_master=True)
        self.client.force_login(master)
        r = self._post(reverse("companies:master_delete", args=[self.company.pk]), reason="pedido por e-mail")
        self.assertRedirects(r, reverse("companies:master_list"), fetch_redirect_response=False)
        self.assertFalse(Company.objects.filter(pk=self.company.pk).exists())
        self.assertTrue(CompanyDeletionRecord.objects.get().requested_by_master)
        _ = date.today()
