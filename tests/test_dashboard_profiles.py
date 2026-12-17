from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.analytics.models import AccountInsightSnapshot, MediaInsight
from apps.analytics.realtime import last_sync
from apps.campaigns.models import Campaign
from apps.publications.models import PublicationStatus

from .factories import make_account, make_company, make_publication, make_user


class DashboardProfileTests(TestCase):
    def setUp(self):
        cache.clear()
        self.company = make_company()
        self.other_company = make_company("empresa-b")
        self.user = make_user("dashboard@example.com", self.company)
        self.a = make_account(self.company, "11", username="perfil-a", followers_count=123)
        self.b = make_account(self.company, "22", username="perfil-b", followers_count=456)
        self.foreign = make_account(self.other_company, "33", username="privado", followers_count=999)
        self.client.force_login(self.user)
        self.url = reverse("dashboard:home")
        now = timezone.now()
        for account, reach in ((self.a, 10), (self.b, 20), (self.foreign, 90)):
            AccountInsightSnapshot.objects.create(
                company=account.company, social_account=account, date=(now - timedelta(days=1)).date(),
                followers_count=account.followers_count, reach=reach, total_interactions=reach,
            )
            MediaInsight.objects.create(
                company=account.company, social_account=account, media_id=account.external_id,
                caption=account.username, posted_at=now - timedelta(days=1), likes=reach,
            )
            campaign = Campaign.objects.create(company=account.company, name=account.username, status="ATIVA")
            make_publication(
                account.company, account, title=account.username, campaign=campaign,
                status=PublicationStatus.AGENDADO, scheduled_at=now + timedelta(days=1),
            )

    def test_metrics_and_operational_data_are_scoped(self):
        for account, reach in ((self.a, 10), (self.b, 20)):
            response = self.client.get(self.url, {"conta": account.pk})
            self.assertEqual(response.status_code, 200)
            ctx = response.context
            self.assertEqual(ctx["account"], account)
            self.assertEqual(ctx["followers"], account.followers_count)
            self.assertEqual(ctx["summary"]["reach"], reach)
            self.assertEqual(ctx["series"]["reach"], [reach])
            self.assertEqual(sum(x or 0 for x in ctx["monthly"]["reach"]), reach)
            self.assertEqual(ctx["media"]["count"], 1)
            self.assertEqual(ctx["media"]["top"][0].social_account, account)
            self.assertEqual(ctx["counts"]["scheduled"], 1)
            self.assertEqual(ctx["active_campaigns"], 1)
            self.assertEqual(ctx["upcoming"][0].social_account, account)
            self.assertEqual(sum(x["n"] for x in ctx["distribution"]), 1)
            self.assertNotContains(response, "@privado")

    def test_selection_persists_and_foreign_id_cannot_change_scope(self):
        self.client.get(self.url, {"conta": self.b.pk})
        for query in ({}, {"conta": self.foreign.pk}, {"conta": "invalid"}, {"conta": "9" * 40}):
            response = self.client.get(self.url, query)
            self.assertEqual(response.context["account"], self.b)
            self.assertEqual(response.context["followers"], 456)

    def test_refresh_is_pinned_to_profile_and_does_not_change_session(self):
        first = self.client.get(self.url, {"conta": self.a.pk})
        self.client.get(self.url, {"conta": self.b.pk})
        refreshed = self.client.get(first.context["dashboard_refresh_url"], HTTP_HX_REQUEST="true")
        self.assertEqual(refreshed.context["account"], self.a)
        self.assertEqual(self.client.get(self.url).context["account"], self.b)

    def test_badge_only_reports_selected_profile_sync(self):
        synced_at = timezone.now()
        cache.set(f"axion:last-sync:{self.company.pk}", synced_at)
        cache.set(f"axion:last-sync-account:{self.company.pk}:{self.a.pk}", synced_at)
        self.assertEqual(last_sync(self.company, self.a), synced_at)
        self.assertIsNone(last_sync(self.company, self.b))
        self.assertIsNone(last_sync(self.company, self.foreign))
        self.assertContains(self.client.get(self.url, {"conta": self.a.pk}), "sincronizado às")
        self.assertContains(self.client.get(self.url, {"conta": self.b.pk}), "Aguardando sincronização")
        self.assertNotContains(self.client.get(self.url, {"conta": self.b.pk}), "sincronizado às")

    def tearDown(self):
        cache.clear()
