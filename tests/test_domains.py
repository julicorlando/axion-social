from django.test import TestCase, override_settings


@override_settings(SITE_URL="https://social.applanner.com.br", SECURE_SSL_REDIRECT=False)
class DominiosTests(TestCase):
    def test_novo_dominio_abre_a_plataforma(self):
        for host in ("axionsocial.dev.br", "www.axionsocial.dev.br"):
            r = self.client.get("/termos/", HTTP_HOST=host)
            self.assertEqual(r.status_code, 200, host)

    def test_conexao_meta_vai_para_dominio_canonico(self):
        r = self.client.get("/integracoes/instagram/conectar/?x=1", HTTP_HOST="axionsocial.dev.br")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], "https://social.applanner.com.br/integracoes/instagram/conectar/?x=1")
        r = self.client.get("/termos/", HTTP_HOST="evil.example.com")
        self.assertEqual(r.status_code, 400)
