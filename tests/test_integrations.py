import base64
import hashlib
import hmac
import json
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.api.models import ApiKey
from apps.instagram import oauth
from apps.instagram.models import WebhookEvent
from apps.media_library.services import signed_media_url
from apps.publications.models import Publication

from .factories import PASSWORD, make_account, make_company, make_image, make_publication, make_user

SECRET = "app-secret-teste"


def _signed_request(payload, secret=SECRET):
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()).decode().rstrip("=")
    return f"{sig}.{body}"


@override_settings(INSTAGRAM_APP_ID="123", INSTAGRAM_APP_SECRET=SECRET, META_WEBHOOK_VERIFY_TOKEN="verifica",
                   SITE_URL="https://social.exemplo.com")
class OAuthTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("o@e.com", self.company)
        self.other = make_user("x@e.com", self.company)

    def test_url_de_autorizacao_oficial(self):
        state = oauth.create_state(self.user, self.company, "instagram")
        url = oauth.instagram_authorize_url(state)
        self.assertTrue(url.startswith("https://www.instagram.com/oauth/authorize?"))
        self.assertIn("instagram_business_content_publish", url)
        self.assertIn("integracoes%2Finstagram%2Fcallback", url)

    def test_state_uso_unico_e_vinculado_ao_usuario(self):
        state = oauth.create_state(self.user, self.company, "instagram")
        with self.assertRaises(oauth.OAuthError):
            oauth.consume_state(state, self.other, "instagram")
        state = oauth.create_state(self.user, self.company, "instagram")
        self.assertEqual(oauth.consume_state(state, self.user, "instagram"), self.company)
        with self.assertRaises(oauth.OAuthError):
            oauth.consume_state(state, self.user, "instagram")

    def test_codigo_nao_reutilizavel(self):
        oauth.guard_code_reuse("abc")
        with self.assertRaises(oauth.OAuthError):
            oauth.guard_code_reuse("abc")

    def test_callback_conecta_conta(self):
        self.client.post(reverse("accounts:login"), {"email": "o@e.com", "password": PASSWORD})
        state = oauth.create_state(self.user, self.company, "instagram")

        def fake(method, url, params=None, data=None, **kw):
            if "oauth/access_token" in url:
                return {"access_token": "curto", "user_id": "999",
                        "permissions": "instagram_business_basic,instagram_business_content_publish"}
            if url.endswith("/access_token"):
                return {"access_token": "LONGO", "expires_in": 5184000}
            if url.endswith("/me"):
                return {"user_id": "1784999", "id": "999", "username": "applannerbr", "account_type": "BUSINESS",
                        "followers_count": 1200}
            return {"success": True}

        with mock.patch("apps.instagram.oauth.request", fake), mock.patch("apps.instagram.client.request", fake):
            r = self.client.get(reverse("instagram:callback"), {"code": "XYZ#_", "state": state})
        self.assertEqual(r.status_code, 302)
        acc = self.company.social_accounts.get()
        self.assertEqual(acc.username, "applannerbr")
        self.assertEqual(acc.access_token, "LONGO")
        self.assertEqual(acc.followers_count, 1200)


@override_settings(INSTAGRAM_APP_SECRET=SECRET, META_WEBHOOK_VERIFY_TOKEN="verifica", SITE_URL="https://social.exemplo.com")
class WebhookAndDeletionTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.account = make_account(self.company, external_id="1784")

    def test_verificacao_do_webhook(self):
        url = reverse("meta_webhook")
        r = self.client.get(url, {"hub.mode": "subscribe", "hub.verify_token": "verifica", "hub.challenge": "42"})
        self.assertEqual(r.content, b"42")
        r = self.client.get(url, {"hub.mode": "subscribe", "hub.verify_token": "errado", "hub.challenge": "42"})
        self.assertEqual(r.status_code, 403)

    def _post(self, body, secret=SECRET):
        raw = json.dumps(body).encode()
        sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        with mock.patch("apps.instagram.tasks.process_pending_webhooks.delay"):
            return self.client.post(reverse("meta_webhook"), raw, content_type="application/json",
                                    HTTP_X_HUB_SIGNATURE_256=sig)

    def test_assinatura_e_deduplicacao(self):
        body = {"object": "instagram", "entry": [{"id": "1784", "time": 1, "changes": [
            {"field": "comments", "value": {"id": "c1", "text": "Amei!", "from": {"id": "5", "username": "cliente"},
                                            "media": {"id": "m1"}}}]}]}
        self.assertEqual(self._post(body, secret="invalido").status_code, 403)
        self.assertEqual(self._post(body).status_code, 200)
        self.assertEqual(self._post(body).status_code, 200)
        self.assertEqual(WebhookEvent.objects.count(), 1)
        from apps.inbox.models import InstagramComment
        from apps.instagram.tasks import process_pending_webhooks

        process_pending_webhooks()
        c = InstagramComment.objects.get()
        self.assertEqual((c.company, c.username, c.text), (self.company, "cliente", "Amei!"))

    def test_callback_exclusao_de_dados(self):
        from apps.inbox.models import Conversation, DirectMessage

        conv = Conversation.objects.create(company=self.company, social_account=self.account, participant_id="99")
        DirectMessage.objects.create(conversation=conv, message_id="m1", text="oi")
        r = self.client.post(reverse("meta_data_deletion"), {"signed_request": _signed_request({"user_id": "1784"})})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn("confirmation_code", data)
        self.assertTrue(data["url"].startswith("https://social.exemplo.com/exclusao-de-dados/status/"))
        self.account.refresh_from_db()
        self.assertEqual(self.account.access_token, "")
        self.assertFalse(Conversation.objects.exists())
        self.assertFalse(DirectMessage.objects.exists())
        r = self.client.post(reverse("meta_data_deletion"), {"signed_request": _signed_request({"user_id": "1"}, "x")})
        self.assertEqual(r.status_code, 400)

    def test_desautorizacao(self):
        self.client.post(reverse("meta_deauthorize"), {"signed_request": _signed_request({"user_id": "1784"})})
        self.account.refresh_from_db()
        self.assertEqual(self.account.status, "DESCONECTADA")


class SignedMediaTests(TestCase):
    def test_url_assinada(self):
        company = make_company()
        asset = make_image(company)
        url = signed_media_url(asset)
        path = url.split("://", 1)[1].split("/", 1)[1]
        self.assertEqual(self.client.get("/" + path).status_code, 200)
        self.assertEqual(self.client.get("/" + path[:-3] + "xyz/").status_code, 404)
        # a rota autenticada da biblioteca não é pública
        self.assertEqual(self.client.get(reverse("media_library:file", args=[asset.uuid, "original"])).status_code, 302)


class ApiAndMcpTests(TestCase):
    def setUp(self):
        self.a, self.b = make_company("a"), make_company("b")
        self.user = make_user("api@a.com", self.a)
        self.key_obj, self.key = ApiKey.generate(self.a, "teste", ["read", "write"], self.user)
        make_publication(self.b, title="Da empresa B")
        make_publication(self.a, title="Da empresa A")

    def auth(self, key=None):
        return {"HTTP_AUTHORIZATION": f"Bearer {key or self.key}"}

    def test_api_isolada_por_empresa(self):
        r = self.client.get("/api/v1/publicacoes/", **self.auth())
        self.assertEqual(r.status_code, 200)
        titles = [p["title"] for p in r.json()["results"]]
        self.assertEqual(titles, ["Da empresa A"])
        self.assertEqual(self.client.get("/api/v1/publicacoes/", HTTP_AUTHORIZATION="Bearer axs_invalida").status_code, 401)

    def test_escopo_publish_obrigatorio(self):
        pub = Publication.objects.get(title="Da empresa A")
        r = self.client.post(f"/api/v1/publicacoes/{pub.uuid}/schedule/", {"scheduled_at": "2030-01-01T10:00:00-03:00"},
                             content_type="application/json", **self.auth())
        self.assertEqual(r.status_code, 403)

    def test_criar_via_api(self):
        acc = make_account(self.a)
        r = self.client.post("/api/v1/publicacoes/", {"title": "Via API", "caption": "Olá", "post_type": "IMAGEM",
                                                      "social_account": acc.pk}, content_type="application/json", **self.auth())
        self.assertEqual(r.status_code, 201, r.content)
        other = make_account(self.b, external_id="999")
        r = self.client.post("/api/v1/publicacoes/", {"title": "X", "social_account": other.pk},
                             content_type="application/json", **self.auth())
        self.assertEqual(r.status_code, 400)

    def test_mcp(self):
        def rpc(method, params=None, i=1):
            return self.client.post("/mcp/", {"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}},
                                    content_type="application/json", **self.auth())

        self.assertEqual(self.client.post("/mcp/", {}, content_type="application/json").status_code, 401)
        self.assertEqual(rpc("initialize").json()["result"]["serverInfo"]["name"], "axion-social")
        names = [t["name"] for t in rpc("tools/list").json()["result"]["tools"]]
        self.assertIn("criar_rascunho", names)
        res = rpc("tools/call", {"name": "criar_rascunho", "arguments": {"titulo": "Do agente", "legenda": "Texto"}}).json()
        self.assertFalse(res["result"]["isError"])
        self.assertTrue(Publication.objects.filter(company=self.a, title="Do agente", status="RASCUNHO").exists())
        res = rpc("tools/call", {"name": "agendar_publicacao", "arguments": {"uuid": "x", "data_hora": "2030-01-01"}}).json()
        self.assertTrue(res["result"]["isError"])  # sem escopo publish


class HealthTests(TestCase):
    def test_health(self):
        r = self.client.get("/health/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")


@override_settings(FACEBOOK_APP_ID="999", FACEBOOK_APP_SECRET=SECRET, FACEBOOK_LOGIN_CONFIG_ID="cfg123", INSTAGRAM_APP_ID="",
                   SITE_URL="https://social.exemplo.com")
class UnifiedLoginTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("u@e.com", self.company)

    def test_url_usa_config_id(self):
        url = oauth.facebook_authorize_url("abc")
        self.assertIn("config_id=cfg123", url)
        self.assertNotIn("scope=", url)

    def test_conectar_instagram_redireciona_para_login_unificado(self):
        self.client.post(reverse("accounts:login"), {"email": "u@e.com", "password": PASSWORD})
        r = self.client.get(reverse("instagram:connect"))
        self.assertRedirects(r, reverse("instagram:facebook_connect"), fetch_redirect_response=False)

    def test_callback_com_token_de_usuario_do_sistema(self):
        self.client.post(reverse("accounts:login"), {"email": "u@e.com", "password": PASSWORD})
        state = oauth.create_state(self.user, self.company, "facebook")

        def fake(method, url, params=None, data=None, **kw):
            if url.endswith("/oauth/access_token"):
                return {"access_token": "SUAT", "token_type": "bearer"}
            if url.endswith("/debug_token"):
                return {"data": {"scopes": ["instagram_basic", "instagram_content_publish"], "expires_at": 0,
                                 "granular_scopes": [{"scope": "instagram_basic", "target_ids": ["1784"]}]}}
            if url.endswith("/me/accounts"):
                return {"data": []}
            if url.endswith("/1784"):
                return {"id": "1784", "username": "applannerbr", "followers_count": 10}
            return {}

        with mock.patch("apps.instagram.oauth.request", fake), mock.patch("apps.instagram.client.request", fake):
            r = self.client.get(reverse("instagram:facebook_callback"), {"code": "c1", "state": state})
        self.assertEqual(r.status_code, 302)
        acc = self.company.social_accounts.get()
        self.assertEqual((acc.username, acc.provider, acc.access_token), ("applannerbr", "FACEBOOK_LOGIN", "SUAT"))
        self.assertIsNone(acc.token_expires_at)
        self.assertEqual(acc.graph_host, "https://graph.facebook.com")

    @override_settings(FACEBOOK_LOGIN_PAGE_CONFIG_ID="cfgpage")
    def test_url_via_pagina_usa_config_de_token_de_usuario(self):
        url = oauth.facebook_authorize_url("abc", via_page=True)
        self.assertIn("config_id=cfgpage", url)

    def test_url_via_pagina_sem_config_falha(self):
        with self.assertRaises(oauth.OAuthError):
            oauth.facebook_authorize_url("abc", via_page=True)

    def test_callback_com_token_de_usuario_grava_pagina(self):
        self.client.post(reverse("accounts:login"), {"email": "u@e.com", "password": PASSWORD})
        state = oauth.create_state(self.user, self.company, "facebook")

        def fake(method, url, params=None, data=None, **kw):
            if url.endswith("/oauth/access_token"):
                return {"access_token": "USERTOKEN", "token_type": "bearer"}
            if url.endswith("/debug_token"):
                return {"data": {"type": "USER", "scopes": ["instagram_basic", "instagram_content_publish"],
                                 "expires_at": 0}}
            if url.endswith("/me/assigned_instagram_accounts"):
                raise AssertionError("token de usuário não deve usar contas atribuídas")
            if url.endswith("/me/accounts"):
                return {"data": [{"id": "page1", "instagram_business_account": {"id": "1784"}}]}
            if url.endswith("/1784"):
                return {"id": "1784", "username": "applannerbr"}
            return {}

        with mock.patch("apps.instagram.oauth.request", fake), mock.patch("apps.instagram.client.request", fake):
            r = self.client.get(reverse("instagram:facebook_callback"), {"code": "c2", "state": state})
        self.assertEqual(r.status_code, 302)
        acc = self.company.social_accounts.get()
        self.assertEqual((acc.username, acc.page_id, acc.access_token), ("applannerbr", "page1", "USERTOKEN"))

    def test_callback_token_de_usuario_pagina_via_portfolio(self):
        self.client.post(reverse("accounts:login"), {"email": "u@e.com", "password": PASSWORD})
        state = oauth.create_state(self.user, self.company, "facebook")

        def fake(method, url, params=None, data=None, **kw):
            if url.endswith("/oauth/access_token"):
                return {"access_token": "USERTOKEN", "token_type": "bearer"}
            if url.endswith("/debug_token"):
                return {"data": {"type": "USER", "scopes": ["instagram_basic", "instagram_content_publish"],
                                 "granular_scopes": [{"scope": "instagram_basic", "target_ids": ["1784"]},
                                                     {"scope": "pages_messaging", "target_ids": ["page9"]}]}}
            if url.endswith("/me/accounts"):
                return {"data": []}
            if url.endswith("/page9"):
                return {"id": "page9", "instagram_business_account": {"id": "1784"}}
            if url.endswith("/1784"):
                return {"id": "1784", "username": "applannerbr"}
            return {}

        with mock.patch("apps.instagram.oauth.request", fake), mock.patch("apps.instagram.client.request", fake):
            self.client.get(reverse("instagram:facebook_callback"), {"code": "c3", "state": state})
        self.assertEqual(self.company.social_accounts.get().page_id, "page9")
