from unittest import mock

from django.test import TestCase
from django.urls import reverse

from apps.growth.models import ProfileAudit

from .factories import PASSWORD, make_company, make_user


class ManualProfileReanalysisTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("reanalise@example.com", self.company)
        self.client.login(email=self.user.email, password=PASSWORD)
        self.old = ProfileAudit.objects.create(
            company=self.company, created_by=self.user, username="perfilteste",
            niche="Comércio", goal="Gestão de Instagram", status=ProfileAudit.STATUS_DONE,
            profile={"name": "Perfil"}, metrics={"followers": 100}, score=80, ai_text="Diagnóstico antigo",
        )
        self.url = reverse("growth:audit_detail", args=[self.old.pk])

    def test_reanalysis_creates_fresh_job_and_preserves_previous(self):
        with mock.patch("apps.growth.tasks.wake_audits") as wake, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, {"action": "reanalyze"})
        fresh = ProfileAudit.objects.exclude(pk=self.old.pk).get()
        self.assertEqual(response.url, reverse("growth:audit_detail", args=[fresh.pk]))
        self.assertEqual(fresh.company_id, self.company.pk)
        self.assertEqual(fresh.created_by_id, self.user.pk)
        self.assertEqual((fresh.username, fresh.niche, fresh.goal), (self.old.username, self.old.niche, self.old.goal))
        self.assertEqual(fresh.status, ProfileAudit.STATUS_PENDING)
        self.assertEqual((fresh.profile, fresh.metrics, fresh.ai_text), ({}, {}, ""))
        self.assertIsNone(fresh.score)
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, ProfileAudit.STATUS_DONE)
        self.assertEqual(self.old.metrics, {"followers": 100})
        self.assertEqual(self.old.ai_text, "Diagnóstico antigo")
        wake.assert_called_once()

    def test_duplicate_click_reuses_pending_job(self):
        with mock.patch("apps.growth.tasks.wake_audits"), self.captureOnCommitCallbacks(execute=True):
            first = self.client.post(self.url, {"action": "reanalyze"})
            second = self.client.post(self.url, {"action": "reanalyze"})
        self.assertEqual(first.url, second.url)
        self.assertEqual(ProfileAudit.objects.filter(company=self.company).count(), 2)

    def test_other_company_cannot_reanalyze(self):
        other = make_company(slug="outra-empresa")
        audit = ProfileAudit.objects.create(company=other, username="externo", status=ProfileAudit.STATUS_DONE)
        response = self.client.post(reverse("growth:audit_detail", args=[audit.pk]), {"action": "reanalyze"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(ProfileAudit.objects.filter(company=other).count(), 1)
