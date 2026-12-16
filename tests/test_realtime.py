from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.analytics.models import MediaInsight
from apps.analytics.realtime import last_sync, quick_sync
from apps.inbox.models import InstagramComment

from .factories import PASSWORD, make_account, make_company, make_user


class FakeClient:
    def __init__(self, comments_count):
        self.comments_count = comments_count
        self.calls = []

    def get(self, path, **params):
        self.calls.append(path)
        if path.endswith("/media"):
            return {"data": [{"id": "m1", "caption": "Oi", "media_type": "IMAGE", "permalink": "https://ig/p/1",
                              "timestamp": "2099-01-01T10:00:00+0000", "like_count": 5,
                              "comments_count": self.comments_count}]}
        if path.endswith("/comments"):
            return {"data": [{"id": "c1", "text": "Top!", "username": "cliente", "timestamp": "2099-01-01T11:00:00+0000",
                              "from": {"id": "999"}, "replies": {"data": [{"id": "c2", "text": "Obrigado",
                                                                           "username": "conta",
                                                                           "from": {"id": "1784"}}]}}]}
        return {}


class QuickSyncTests(TestCase):
    def setUp(self):
        cache.clear()
        self.company = make_company()
        self.account = make_account(self.company)
        self.account.granted_scopes = ["instagram_business_basic", "instagram_business_manage_comments"]
        self.account.save()

    def _run(self, client):
        with mock.patch("apps.analytics.realtime.GraphClient.for_account", return_value=client), \
             mock.patch("apps.analytics.realtime.sync_profile"):
            return quick_sync(self.account)

    def test_sincroniza_midias_e_comentarios_novos(self):
        summary = self._run(FakeClient(1))
        self.assertEqual(summary, {"midias": 1, "novas": 1, "comentarios": 2})
        mi = MediaInsight.objects.get(media_id="m1")
        self.assertEqual((mi.likes, mi.comments), (5, 1))
        self.assertTrue(InstagramComment.objects.get(comment_id="c2").is_own)
        self.assertEqual(InstagramComment.objects.get(comment_id="c2").parent_id, "c1")
        self.assertIsNotNone(last_sync(self.company))

    def test_nao_busca_comentarios_se_contador_nao_mudou(self):
        self._run(FakeClient(1))
        client = FakeClient(1)
        self._run(client)
        self.assertFalse(any(p.endswith("/comments") for p in client.calls))

    def test_dashboard_mostra_selo_ao_vivo(self):
        user = make_user("dono@e.com", self.company)
        self.client.login(email=user.email, password=PASSWORD)
        self._run(FakeClient(0))
        resp = self.client.get(reverse("dashboard:home"))
        self.assertContains(resp, "Ao vivo")
        self.assertContains(resp, 'id="live-stats"')


class HistoricoTests(TestCase):
    def setUp(self):
        self.company = make_company("hist")
        self.account = make_account(self.company)
        self.account.granted_scopes = ["instagram_basic", "instagram_content_publish"]
        self.account.save()

    def test_importa_todas_as_publicacoes_paginando_e_sem_insights_sem_permissao(self):
        from apps.analytics.services import sync_media

        calls = []

        class C:
            def get(self, path, **params):
                calls.append((path, params.get("after")))
                if path.endswith("/media") and not params.get("after"):
                    return {"data": [{"id": "a", "like_count": 3, "comments_count": 1,
                                      "timestamp": "2099-01-01T10:00:00+0000"}],
                            "paging": {"cursors": {"after": "X"}, "next": "https://n"}}
                if path.endswith("/media"):
                    return {"data": [{"id": "b", "like_count": 7, "comments_count": 2,
                                      "timestamp": "2099-01-02T10:00:00+0000"}], "paging": {}}
                raise AssertionError("não deveria pedir insights sem permissão")

        self.assertEqual(sync_media(self.account, C()), 2)
        self.assertEqual(MediaInsight.objects.filter(social_account=self.account).count(), 2)

    def test_resumo_usa_curtidas_das_publicacoes_quando_insights_indisponiveis(self):
        import datetime

        from django.utils import timezone

        from apps.analytics.selectors import account_summary

        MediaInsight.objects.create(social_account=self.account, company=self.company, media_id="m", likes=10,
                                    comments=4, posted_at=timezone.now())
        today = timezone.now().date()
        s = account_summary(self.company, today - datetime.timedelta(days=7), today)
        self.assertEqual((s["likes"], s["comments"], s.get("from_posts")), (10, 4, True))
