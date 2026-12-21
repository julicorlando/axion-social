import json
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.ads import services
from apps.ads.models import AdAccount, AdCampaign, AdInsightDaily, AdsConnection
from apps.analytics.models import MediaInsight
from apps.instagram.client import MetaAPIError
from apps.instagram.models import OAuthState

from .factories import make_account, make_company, make_user


class FakeAds:
    def __init__(self, fail_on=None):
        self.calls, self.fail_on, self.n = [], fail_on, 0

    def __call__(self, method, url, params=None, data=None, headers=None, timeout=None):
        path = url.split("/v", 1)[1].split("/", 1)[1] if "/v" in url else url
        payload = data or params or {}
        self.calls.append((method, path, payload))
        if self.fail_on and path.endswith(self.fail_on) and method == "POST":
            raise MetaAPIError("Recusado pela Meta", code=100)
        if path == "debug_token":
            return {"data": {"scopes": ["ads_read", "ads_management", "business_management"], "expires_at": 0}}
        if path == "me":
            return {"id": "FB1", "name": "Juliano"}
        if path == "me/adaccounts":
            return {"data": [{"id": "act_99", "name": "Salão MF", "currency": "BRL", "account_status": 1,
                              "amount_spent": "12345"}]}
        if path == "act_99/campaigns" and method == "GET":
            return {"data": [{"id": "CMP1", "name": "Natal", "objective": "OUTCOME_ENGAGEMENT", "status": "ACTIVE",
                              "effective_status": "ACTIVE", "daily_budget": "2000"}]}
        if path == "act_99/insights":
            d = str(timezone.localdate())
            return {"data": [{"campaign_id": "CMP1", "date_start": d, "spend": "18.50", "impressions": "4000",
                              "reach": "3100", "clicks": "80",
                              "actions": [{"action_type": "post_engagement", "value": "120"}]}]}
        if path == "search":
            return {"data": [{"key": "254321", "name": "Carpina", "region": "Pernambuco"}]}
        if method == "POST":
            self.n += 1
            return {"id": f"NEW{self.n}", "success": True}
        if method == "DELETE":
            return {"success": True}
        return {}

    def posts(self, suffix):
        return [p for m, path, p in self.calls if m == "POST" and path.endswith(suffix)]


@override_settings(FACEBOOK_APP_ID="app", FACEBOOK_APP_SECRET="sec", SITE_URL="https://social.exemplo.com")
class AdsTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("a@e.com", self.company)
        self.ig = make_account(self.company, external_id="17841400000")
        self.client.force_login(self.user)

    def _connect(self, fake):
        with mock.patch("apps.instagram.client.request", fake), mock.patch("apps.ads.services.request", fake):
            return services.save_connection(self.company, self.user, {"access_token": "T", "expires_in": 5184000})

    def test_conectar_importa_contas_e_sincroniza(self):
        fake = FakeAds()
        conn = self._connect(fake)
        self.assertTrue(conn.can_manage)
        acc = AdAccount.objects.get(company=self.company)
        self.assertTrue(acc.is_active)
        self.assertEqual(acc.social_account, self.ig)
        self.assertEqual(acc.amount_spent, Decimal("123.45"))
        with mock.patch("apps.instagram.client.request", fake):
            services.sync_company(self.company)
        camp = AdCampaign.objects.get(campaign_id="CMP1")
        self.assertEqual(camp.daily_budget, Decimal("20.00"))
        day = AdInsightDaily.objects.get(campaign=camp)
        self.assertEqual(day.results, 120)
        today = timezone.localdate()
        s = services.summary(self.company, today - timedelta(days=6), today)
        self.assertEqual(s["spend"], Decimal("18.50"))
        self.assertEqual(s["cpr"], Decimal("0.15"))
        r = self.client.get(reverse("ads:dashboard"))
        self.assertContains(r, "Natal")
        self.assertContains(r, "R$ 18,50")

    def test_sem_permissao_de_anuncios_recusa(self):
        fake = FakeAds()
        fake_debug = lambda *a, **k: {"data": {"scopes": ["pages_show_list"]}}  # noqa: E731
        with mock.patch("apps.ads.services.request", fake_debug), mock.patch("apps.instagram.client.request", fake):
            with self.assertRaises(services.AdsError):
                services.save_connection(self.company, self.user, {"access_token": "T"})

    def test_pausar_e_orcamento(self):
        fake = FakeAds()
        self._connect(fake)
        with mock.patch("apps.instagram.client.request", fake):
            services.sync_company(self.company)
            camp = AdCampaign.objects.get(campaign_id="CMP1")
            r = self.client.post(reverse("ads:campaign_status", args=[camp.pk]), {"active": "0"})
            self.assertEqual(r.status_code, 302)
            r = self.client.post(reverse("ads:campaign_budget", args=[camp.pk]), {"daily_budget": "35,50"})
        camp.refresh_from_db()
        self.assertEqual(camp.status, "PAUSED")
        self.assertEqual(camp.daily_budget, Decimal("35.50"))
        self.assertEqual(fake.posts("CMP1")[-1]["daily_budget"], 3550)

    def test_impulsionar_post(self):
        fake = FakeAds()
        self._connect(fake)
        MediaInsight.objects.create(social_account=self.ig, company=self.company, media_id="IGM1",
                                    media_product_type="FEED", posted_at=timezone.now())
        with mock.patch("apps.instagram.client.request", fake):
            r = self.client.get(reverse("ads:boost", args=["IGM1"]))
            self.assertContains(r, "Investimento máximo")
            acc = AdAccount.objects.get(company=self.company)
            r = self.client.post(reverse("ads:boost", args=["IGM1"]), {
                "ad_account": acc.pk, "objective": "OUTCOME_ENGAGEMENT", "daily_budget": "15", "days": "7",
                "cities": "254321", "radius_km": "20", "age_min": "18", "age_max": "55", "gender": "2",
                "activate": "on", "confirm": "on"})
        self.assertEqual(r.status_code, 302, getattr(r, "context", {}) and r.context["form"].errors)
        camp = AdCampaign.objects.get(source_media_id="IGM1")
        self.assertTrue(camp.created_by_axion)
        self.assertEqual(camp.status, "ACTIVE")
        adset = fake.posts("act_99/adsets")[0]
        self.assertEqual(adset["daily_budget"], 1500)
        t = json.loads(adset["targeting"])
        self.assertEqual(t["geo_locations"]["cities"][0]["key"], "254321")
        self.assertEqual(t["genders"], [2])
        creative = fake.posts("act_99/adcreatives")[0]
        self.assertEqual(creative["source_instagram_media_id"], "IGM1")
        self.assertEqual(creative["instagram_user_id"], "17841400000")
        self.assertEqual(fake.posts("act_99/campaigns")[0]["status"], "PAUSED")

    def test_impulsionar_exige_confirmacao(self):
        fake = FakeAds()
        self._connect(fake)
        MediaInsight.objects.create(social_account=self.ig, company=self.company, media_id="IGM1",
                                    posted_at=timezone.now())
        acc = AdAccount.objects.get(company=self.company)
        with mock.patch("apps.instagram.client.request", fake):
            r = self.client.post(reverse("ads:boost", args=["IGM1"]), {
                "ad_account": acc.pk, "objective": "OUTCOME_ENGAGEMENT", "daily_budget": "15", "days": "7",
                "radius_km": "20", "age_min": "18", "age_max": "65"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(fake.posts("act_99/campaigns"))

    def test_falha_apaga_campanha_incompleta(self):
        fake = FakeAds(fail_on="adcreatives")
        self._connect(fake)
        acc = AdAccount.objects.get(company=self.company)
        with mock.patch("apps.instagram.client.request", fake):
            with self.assertRaises(services.AdsError):
                services.boost_post(ad_account=acc, media_id="IGM1", user=self.user, objective="OUTCOME_AWARENESS",
                                    daily_budget=10, days=3, targeting={}, activate=True)
        self.assertTrue(any(m == "DELETE" for m, _, _ in fake.calls))
        self.assertFalse(AdCampaign.objects.filter(source_media_id="IGM1").exists())

    def test_limites_de_orcamento(self):
        fake = FakeAds()
        self._connect(fake)
        acc = AdAccount.objects.get(company=self.company)
        with self.assertRaises(services.AdsError):
            services.boost_post(ad_account=acc, media_id="X", user=self.user, objective="OUTCOME_AWARENESS",
                                daily_budget=5000, days=3, targeting={}, activate=True)

    def test_callback_do_facebook_desvia_para_anuncios(self):
        state = OAuthState.objects.create(state="st-ads", provider="ads", user=self.user, company=self.company,
                                          expires_at=timezone.now() + timedelta(minutes=5))
        fake = FakeAds()
        with mock.patch("apps.instagram.oauth.request", return_value={"access_token": "T"}), \
                mock.patch("apps.instagram.oauth.guard_code_reuse"), \
                mock.patch("apps.ads.services.request", fake), mock.patch("apps.instagram.client.request", fake):
            r = self.client.get(reverse("instagram:facebook_callback"), {"state": state.state, "code": "abc"})
        self.assertRedirects(r, reverse("ads:accounts"), fetch_redirect_response=False)
        self.assertTrue(AdsConnection.objects.filter(company=self.company).exists())

    def test_conectar_redireciona_para_facebook_com_escopos(self):
        r = self.client.get(reverse("ads:connect"))
        self.assertEqual(r.status_code, 302)
        self.assertIn("ads_management", r["Location"])
        self.assertTrue(OAuthState.objects.filter(provider="ads").exists())

    def test_cliente_ve_painel_mas_nao_gerencia(self):
        client_user = make_user("c@e.com", self.company, role="CLIENTE")
        self.client.force_login(client_user)
        self.assertEqual(self.client.get(reverse("ads:dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("ads:boost_pick")).status_code, 403)

    def test_outra_empresa_nao_acessa_campanha(self):
        fake = FakeAds()
        self._connect(fake)
        with mock.patch("apps.instagram.client.request", fake):
            services.sync_company(self.company)
        camp = AdCampaign.objects.get(campaign_id="CMP1")
        other = make_company(slug="outra")
        self.client.force_login(make_user("o@e.com", other))
        r = self.client.post(reverse("ads:campaign_status", args=[camp.pk]), {"active": "0"})
        self.assertEqual(r.status_code, 404)
        _ = date.today()
