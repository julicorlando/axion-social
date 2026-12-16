from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import LoginHistory
from apps.publications.models import Publication

from .factories import PASSWORD, make_account, make_company, make_publication, make_user


class AuthTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("ana@empresa.com", self.company)

    def test_login_ok_registra_historico(self):
        r = self.client.post(reverse("accounts:login"), {"email": "ANA@empresa.com", "password": PASSWORD})
        self.assertRedirects(r, reverse("dashboard:home"), fetch_redirect_response=False)
        self.assertTrue(LoginHistory.objects.filter(user=self.user, event="login").exists())

    @override_settings(LOGIN_MAX_ATTEMPTS=3)
    def test_bloqueio_apos_tentativas(self):
        for _ in range(3):
            self.client.post(reverse("accounts:login"), {"email": "ana@empresa.com", "password": "errada"})
        r = self.client.post(reverse("accounts:login"), {"email": "ana@empresa.com", "password": PASSWORD})
        self.assertEqual(r.status_code, 429)

    def test_2fa_exige_codigo(self):
        import pyotp

        self.user.totp_secret = pyotp.random_base32()
        self.user.totp_enabled = True
        self.user.save()
        r = self.client.post(reverse("accounts:login"), {"email": "ana@empresa.com", "password": PASSWORD})
        self.assertRedirects(r, reverse("accounts:login_2fa"))
        self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 302)  # ainda não logado
        code = pyotp.TOTP(self.user.totp_secret).now()
        r = self.client.post(reverse("accounts:login_2fa"), {"code": code})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 200)

    def test_encerrar_sessao_remota(self):
        from apps.accounts.models import UserSession

        other = self.client_class()
        other.post(reverse("accounts:login"), {"email": "ana@empresa.com", "password": PASSWORD})
        other.get(reverse("dashboard:home"))
        self.client.post(reverse("accounts:login"), {"email": "ana@empresa.com", "password": PASSWORD})
        sess = UserSession.objects.exclude(session_key=self.client.session.session_key).first()
        self.client.post(reverse("accounts:revoke_session", args=[sess.pk]))
        self.assertEqual(other.get(reverse("dashboard:home")).status_code, 302)


class TokenEncryptionTests(TestCase):
    def test_token_armazenado_criptografado(self):
        acc = make_account(make_company(), access_token="IGQVJ-segredo-123")
        with connection.cursor() as cur:
            cur.execute("SELECT access_token FROM social_accounts_socialaccount WHERE id = %s", [acc.pk])
            raw = cur.fetchone()[0]
        self.assertNotIn("segredo", raw)
        acc.refresh_from_db()
        self.assertEqual(acc.access_token, "IGQVJ-segredo-123")


class TenantIsolationTests(TestCase):
    def setUp(self):
        self.a, self.b = make_company("empresa-a"), make_company("empresa-b")
        self.user_a = make_user("a@a.com", self.a)
        self.pub_b = make_publication(self.b, title="Segredo da B")
        self.client.post(reverse("accounts:login"), {"email": "a@a.com", "password": PASSWORD})

    def test_nao_acessa_publicacao_de_outra_empresa(self):
        r = self.client.get(reverse("publications:detail", args=[self.pub_b.uuid]))
        self.assertEqual(r.status_code, 404)
        r = self.client.get(reverse("publications:list"))
        self.assertNotContains(r, "Segredo da B")

    def test_nao_troca_para_empresa_sem_vinculo(self):
        self.client.post(reverse("companies:switch"), {"company_id": self.b.pk})
        self.assertNotEqual(self.client.session.get("current_company_id"), self.b.pk)

    def test_calendario_isolado(self):
        from django.utils import timezone

        Publication.objects.filter(pk=self.pub_b.pk).update(scheduled_at=timezone.now())
        r = self.client.get(reverse("calendar_editorial:events") + "?datas=0")
        self.assertNotContains(r, "Segredo da B")


class PermissionTests(TestCase):
    def test_cliente_nao_cria_publicacao(self):
        c = make_company()
        make_user("cli@c.com", c, role="CLIENTE")
        self.client.post(reverse("accounts:login"), {"email": "cli@c.com", "password": PASSWORD})
        self.assertEqual(self.client.get(reverse("publications:create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("companies:team")).status_code, 403)

    def test_designer_nao_agenda(self):
        c = make_company()
        make_user("des@c.com", c, role="DESIGNER")
        self.client.post(reverse("accounts:login"), {"email": "des@c.com", "password": PASSWORD})
        r = self.client.post(reverse("publications:create"), {"title": "X", "post_type": "IMAGEM", "timezone": "America/Recife",
                                                              "action": "schedule"})
        self.assertEqual(r.status_code, 403)

    def test_area_master_restrita(self):
        c = make_company()
        make_user("adm@c.com", c)
        self.client.post(reverse("accounts:login"), {"email": "adm@c.com", "password": PASSWORD})
        self.assertEqual(self.client.get(reverse("companies:master_list")).status_code, 403)

    def test_empresa_suspensa_bloqueia(self):
        c = make_company(status="SUSPENSA")
        make_user("s@c.com", c)
        self.client.post(reverse("accounts:login"), {"email": "s@c.com", "password": PASSWORD})
        self.assertRedirects(self.client.get(reverse("publications:list")), reverse("companies:suspended"))
