from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.instagram.client import MetaAPIError, MetaTimeoutError
from apps.publications import services
from apps.publications.models import PostType, Publication
from apps.publications.models import PublicationStatus as S
from apps.publications.validation import validate_publication
from apps.scheduler import tasks

from .factories import make_account, make_company, make_image, make_publication, make_user


class FakeMeta:
    """Simula a Graph API: roteia GET/POST por caminho."""

    def __init__(self, container_status="FINISHED", publish_exc=None, media_list=None):
        self.calls = []
        self.container_status = container_status
        self.publish_exc = publish_exc
        self.media_list = media_list or []

    def __call__(self, method, url, params=None, data=None, headers=None, timeout=None):
        path = url.split("/v", 1)[1].split("/", 1)[1] if "/v" in url else url
        self.calls.append((method, path, data or params))
        if method == "GET" and path.endswith("content_publishing_limit"):
            return {"data": [{"quota_usage": 1, "config": {"quota_total": 50}}]}
        if method == "POST" and path.endswith("/media"):
            return {"id": f"C{len(self.calls)}"}
        if method == "GET" and path.startswith("C"):
            return {"status_code": self.container_status, "status": ""}
        if method == "POST" and path.endswith("media_publish"):
            if self.publish_exc:
                raise self.publish_exc
            return {"id": "MEDIA123"}
        if method == "GET" and path.endswith("/media"):
            return {"data": self.media_list}
        if method == "GET" and path == "MEDIA123":
            return {"permalink": "https://www.instagram.com/p/abc/"}
        if method == "POST" and path.endswith("/comments"):
            return {"id": "COMMENT1"}
        return {}

    def count(self, suffix, method="POST"):
        return sum(1 for m, p, _ in self.calls if m == method and p.endswith(suffix))


@override_settings(SITE_URL="https://social.exemplo.com")
class PublishFlowTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("u@e.com", self.company)
        self.account = make_account(self.company)
        self.img = make_image(self.company)
        self.pub = make_publication(self.company, self.account, [self.img], first_comment="#primeiro")
        services.schedule(self.pub, self.user, timezone.now() + timedelta(minutes=1))
        Publication.objects.filter(pk=self.pub.pk).update(scheduled_at=timezone.now() - timedelta(seconds=5))

    def _dispatch(self):
        with mock.patch.object(tasks.process_publication, "delay") as d, self.captureOnCommitCallbacks(execute=True):
            n = tasks.dispatch_due_publications()
        self.pub.refresh_from_db()
        return n, d

    def test_fluxo_completo_publica_uma_unica_vez(self):
        fake = FakeMeta()
        n, d = self._dispatch()
        self.assertEqual(n, 1)
        self.assertEqual(self.pub.status, S.PROCESSANDO)
        with mock.patch("apps.instagram.client.request", fake):
            tasks.process_publication.run(self.pub.pk, self.pub.lock_token)
        self.pub.refresh_from_db()
        self.assertEqual(self.pub.status, S.PUBLICADO)
        self.assertEqual(self.pub.external_id, "MEDIA123")
        self.assertEqual(self.pub.permalink, "https://www.instagram.com/p/abc/")
        self.assertEqual(self.pub.first_comment_id, "COMMENT1")
        self.assertEqual(fake.count("media_publish"), 1)
        # URL da mídia enviada à Meta é assinada e temporária
        sent = [p for m, path, p in fake.calls if m == "POST" and path.endswith("/media")][0]
        self.assertIn("https://social.exemplo.com/midias/publico/", sent["image_url"])
        # segunda execução com token antigo não publica de novo
        with mock.patch("apps.instagram.client.request", fake):
            self.assertEqual(tasks.process_publication.run(self.pub.pk, "token-velho"), "ignorado")
        self.assertEqual(fake.count("media_publish"), 1)

    def test_despacho_nao_pega_duas_vezes(self):
        self._dispatch()
        n, _ = self._dispatch()
        self.assertEqual(n, 0)

    def test_timeout_vai_para_reconciliacao_e_reconcilia(self):
        fake = FakeMeta(publish_exc=MetaTimeoutError("timeout"))
        self._dispatch()
        with mock.patch("apps.instagram.client.request", fake):
            tasks.process_publication.run(self.pub.pk, self.pub.lock_token)
        self.pub.refresh_from_db()
        self.assertEqual(self.pub.status, S.AGUARDANDO_RECONCILIACAO)
        # a Meta mostra que publicou: reconciliação encontra a mídia, sem nova publicação
        fake2 = FakeMeta(container_status="PUBLISHED", media_list=[{
            "id": "MEDIA123", "caption": self.pub.full_caption, "timestamp": timezone.now().isoformat()}])
        with mock.patch("apps.instagram.client.request", fake2):
            self.assertEqual(tasks.reconcile_one(self.pub), "publicado")
        self.pub.refresh_from_db()
        self.assertEqual(self.pub.status, S.PUBLICADO)
        self.assertEqual(fake2.count("media_publish"), 0)

    def test_reconciliacao_container_pronto_permite_nova_tentativa(self):
        self._dispatch()
        with mock.patch("apps.instagram.client.request", FakeMeta(publish_exc=MetaTimeoutError("x"))):
            tasks.process_publication.run(self.pub.pk, self.pub.lock_token)
        self.pub.refresh_from_db()
        with mock.patch("apps.instagram.client.request", FakeMeta(container_status="FINISHED")):
            self.assertEqual(tasks.reconcile_one(self.pub), "reagendado")
        self.pub.refresh_from_db()
        self.assertEqual(self.pub.status, S.AGENDADO)

    def test_erro_transitorio_reagenda_com_backoff(self):
        self._dispatch()
        fake = FakeMeta(publish_exc=MetaAPIError("Serviço indisponível", status=500, code=2))
        with mock.patch("apps.instagram.client.request", fake):
            tasks.process_publication.run(self.pub.pk, self.pub.lock_token)
        self.pub.refresh_from_db()
        self.assertEqual(self.pub.status, S.AGENDADO)
        self.assertEqual(self.pub.attempts, 1)
        self.assertGreater(self.pub.next_attempt_at, timezone.now())

    def test_token_invalido_falha_e_marca_conta(self):
        self._dispatch()
        fake = FakeMeta(publish_exc=MetaAPIError("Token inválido", status=400, code=190))
        with mock.patch("apps.instagram.client.request", fake):
            tasks.process_publication.run(self.pub.pk, self.pub.lock_token)
        self.pub.refresh_from_db()
        self.account.refresh_from_db()
        self.assertEqual(self.pub.status, S.FALHOU)
        self.assertEqual(self.account.status, "EXPIRADA")

    def test_container_em_processamento_aguarda(self):
        self._dispatch()
        with mock.patch("apps.instagram.client.request", FakeMeta(container_status="IN_PROGRESS")), \
                mock.patch.object(tasks.process_publication, "apply_async") as again:
            tasks.process_publication.run(self.pub.pk, self.pub.lock_token)
        self.pub.refresh_from_db()
        self.assertEqual(self.pub.status, S.PROCESSANDO)
        self.assertTrue(self.pub.container_id)
        again.assert_called_once()

    def test_recupera_publicacao_travada(self):
        self._dispatch()
        Publication.objects.filter(pk=self.pub.pk).update(locked_at=timezone.now() - timedelta(hours=1))
        tasks.recover_stuck_publications()
        self.pub.refresh_from_db()
        self.assertEqual(self.pub.status, S.AGENDADO)


class RulesTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("r@e.com", self.company)

    def test_validacoes(self):
        acc = make_account(self.company)
        wide = make_image(self.company, 2000, 500)
        pub = make_publication(self.company, acc, [wide], caption="#a " * 31)
        errors = " ".join(validate_publication(pub, for_publish=True))
        self.assertIn("proporção", errors)
        self.assertIn("30 hashtags", errors)
        car = make_publication(self.company, acc, [make_image(self.company)], post_type=PostType.CAROUSEL)
        self.assertIn("Carrossel", " ".join(validate_publication(car, for_publish=True)))

    def test_nao_reagenda_publicada(self):
        pub = make_publication(self.company, status=S.PUBLICADO)
        with self.assertRaises(services.PublicationError):
            services.reschedule(pub, self.user, timezone.now() + timedelta(days=1))

    def test_exige_aprovacao_quando_configurado(self):
        self.company.require_approval = True
        self.company.save()
        acc = make_account(self.company)
        pub = make_publication(self.company, acc, [make_image(self.company)])
        with self.assertRaises(services.PublicationError):
            services.schedule(pub, self.user, timezone.now() + timedelta(hours=1))
        services.submit_for_approval(pub, self.user)
        services.decide(pub, self.user, "APROVADO")
        services.schedule(pub, self.user, timezone.now() + timedelta(hours=1))
        self.assertEqual(pub.status, S.AGENDADO)

    def test_feriados(self):
        from datetime import date

        from apps.calendar_editorial.holidays import brazilian_dates, easter

        self.assertEqual(easter(2027), date(2027, 3, 28))
        names = {n for _, n, _ in brazilian_dates(2027)}
        self.assertIn("Dia das Mães", names)
