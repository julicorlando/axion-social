from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.analytics import services as an
from apps.analytics.models import AccountInsightSnapshot, AudienceSnapshot, MediaInsight
from apps.inbox.messaging import handle_comment
from apps.inbox.models import CommentModeration, InstagramComment
from apps.inbox.moderation import reason_to_hide
from apps.instagram import publishing
from apps.publications import services
from apps.publications.models import PostType, Publication
from apps.publications.models import PublicationStatus as S
from apps.publications.validation import validate_publication

from .factories import make_account, make_company, make_image, make_publication, make_user


class Recorder:
    def __init__(self, routes=None):
        self.calls, self.routes = [], routes or {}

    def __call__(self, method, url, params=None, data=None, headers=None, timeout=None):
        path = url.split("/v", 1)[1].split("/", 1)[1] if "/v" in url else url
        payload = data or params or {}
        self.calls.append((method, path, payload))
        for key, val in self.routes.items():
            if key(method, path, payload):
                return val(payload) if callable(val) else val
        return {"id": "X1", "success": True}


class ExtrasPublicacaoTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("u@e.com", self.company)
        self.account = make_account(self.company)
        self.img = make_image(self.company)

    def test_validacao_collab_e_reels(self):
        pub = make_publication(self.company, self.account, [self.img], collaborators=["a", "b", "c", "d"],
                               trial_strategy="MANUAL")
        errs = " ".join(validate_publication(pub))
        self.assertIn("3", errs)
        self.assertIn("Reels", errs)
        story = make_publication(self.company, self.account, [self.img], post_type=PostType.STORY,
                                 collaborators=["amiga"])
        self.assertTrue(any("Stor" in e for e in validate_publication(story)))

    def test_parametros_enviados_para_meta(self):
        pub = make_publication(self.company, self.account, [self.img], collaborators=["maria.salao"],
                               user_tags=[{"username": "cliente1"}])
        params = {}
        publishing._apply_extras(params, pub, pub.ordered_media()[0])
        self.assertEqual(params["collaborators"], '["maria.salao"]')
        self.assertIn('"username": "cliente1"', params["user_tags"])
        self.assertIn('"x"', params["user_tags"])
        self.assertNotIn("trial_params", params)

    def test_desativar_comentarios_em_post_publicado(self):
        pub = make_publication(self.company, self.account, [self.img])
        Publication.objects.filter(pk=pub.pk).update(status=S.PUBLICADO, external_id="M9")
        pub.refresh_from_db()
        rec = Recorder()
        with mock.patch("apps.instagram.client.request", rec):
            services.toggle_comments(pub, self.user)
        pub.refresh_from_db()
        self.assertFalse(pub.comments_enabled)
        self.assertEqual(rec.calls[-1][2].get("comment_enabled"), "false")

    def test_duplicar_copia_extras(self):
        pub = make_publication(self.company, self.account, [self.img], collaborators=["x"], audio_name="Som")
        copy = services.duplicate(pub, self.user)
        self.assertEqual(copy.collaborators, ["x"])
        self.assertEqual(copy.audio_name, "Som")


class ModeracaoTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.account = make_account(self.company)
        self.cfg = CommentModeration.objects.create(company=self.company, active=True,
                                                    blocked_words="golpe\nsiga meu perfil", notify=False)

    def _comment(self, text):
        return InstagramComment.objects.create(company=self.company, social_account=self.account,
                                               comment_id="C" + str(InstagramComment.objects.count()), text=text,
                                               username="fulano")

    def test_regras(self):
        self.assertIsNotNone(reason_to_hide(self.cfg, "Isso é GOLPE!"))
        self.assertIsNotNone(reason_to_hide(self.cfg, "veja www.promo.com"))
        self.assertIsNotNone(reason_to_hide(self.cfg, "@a @b @c olhem"))
        self.assertIsNone(reason_to_hide(self.cfg, "Que penteado lindo 😍"))
        self.assertIsNone(reason_to_hide(self.cfg, "golpeado não é proibido"))

    def test_esconde_via_api(self):
        c = self._comment("isso é golpe")
        rec = Recorder()
        with mock.patch("apps.instagram.client.request", rec):
            handle_comment(self.account, c)
        c.refresh_from_db()
        self.assertTrue(c.is_hidden)
        self.assertTrue(any(p.get("hide") == "true" for _, _, p in rec.calls))
        self.cfg.refresh_from_db()
        self.assertEqual(self.cfg.hidden_count, 1)

    def test_desligada_nao_esconde(self):
        CommentModeration.objects.filter(pk=self.cfg.pk).update(active=False)
        c = self._comment("golpe")
        rec = Recorder()
        with mock.patch("apps.instagram.client.request", rec):
            handle_comment(self.account, c)
        c.refresh_from_db()
        self.assertFalse(c.is_hidden)

    def test_pagina(self):
        user = make_user("m@e.com", self.company)
        self.client.force_login(user)
        r = self.client.get(reverse("inbox:moderation"))
        self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse("inbox:moderation"), {"active": "on", "blocked_words": "spam", "hide_links": "on"})
        self.assertEqual(r.status_code, 302)
        self.cfg.refresh_from_db()
        self.assertEqual(self.cfg.blocked_words, "spam")


def _bd(name, results):
    return {"data": [{"name": name, "total_value": {"breakdowns": [{"results": results}]}}]}


@override_settings(SITE_URL="https://social.exemplo.com")
class NovasMetricasTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.account = make_account(self.company)
        self.account.granted_scopes = ["instagram_business_basic", "instagram_business_manage_insights"]
        self.account.save()

    def test_breakdown_seguidores_e_toques(self):
        routes = {
            (lambda m, p, d: d.get("metric") == "follows_and_unfollows"):
                _bd("follows_and_unfollows", [{"dimension_values": ["FOLLOWER"], "value": 7},
                                              {"dimension_values": ["NON_FOLLOWER"], "value": 2}]),
            (lambda m, p, d: d.get("metric") == "profile_links_taps"):
                _bd("profile_links_taps", [{"dimension_values": ["TEXT"], "value": 4}]),
        }
        from apps.instagram.client import GraphClient

        with mock.patch("apps.instagram.client.request", Recorder(routes)):
            extras = an._account_extras(GraphClient.for_account(self.account), self.account, 0, 86400)
        self.assertEqual(extras["new_followers"], 7)
        self.assertEqual(extras["lost_followers"], 2)
        self.assertEqual(extras["profile_link_taps"], {"TEXT": 4})

    def test_publico(self):
        routes = {(lambda m, p, d: d.get("breakdown") == "city"):
                  _bd("follower_demographics", [{"dimension_values": ["Carpina, Pernambuco"], "value": 60},
                                                {"dimension_values": ["Recife, Pernambuco"], "value": 40}])}
        with mock.patch("apps.instagram.client.request", Recorder(routes)):
            n = an.sync_audience(self.account)
        self.assertEqual(n, 8)
        snap = AudienceSnapshot.objects.get(social_account=self.account, metric="follower_demographics",
                                            breakdown="city")
        self.assertEqual(snap.top()[0], {"label": "Carpina, Pernambuco", "value": 60, "pct": 60.0})

    def test_abas_do_relatorio(self):
        user = make_user("a@e.com", self.company)
        self.client.force_login(user)
        today = timezone.now().date()
        AccountInsightSnapshot.objects.create(social_account=self.account, company=self.company, date=today,
                                              new_followers=5, lost_followers=1, profile_link_taps={"CALL": 2})
        MediaInsight.objects.create(social_account=self.account, company=self.company, media_id="R1",
                                    media_product_type="REELS", posted_at=timezone.now() - timedelta(hours=2),
                                    avg_watch_time_ms=6500, skip_rate=41.5, follows=3, profile_visits=9,
                                    profile_actions={"BIO_LINK_CLICKED": 2})
        AudienceSnapshot.objects.create(social_account=self.account, company=self.company,
                                        metric="follower_demographics", breakdown="gender", data={"F": 80, "M": 20})
        for tab, text in (("crescimento", "Novos seguidores"), ("reels", "Retenção dos Reels"), ("publico", "Mulheres")):
            r = self.client.get(reverse("analytics:report_tab", args=[tab]) + "?periodo=7")
            self.assertContains(r, text)
