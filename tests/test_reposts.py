import io
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.inbox import messaging
from apps.inbox.models import AutoReplyRule, Conversation
from apps.publications.models import PostType, PublicationStatus
from apps.reposts import services
from apps.reposts.models import ClientRepost

from .factories import PASSWORD, make_account, make_company, make_user

CDN = "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=123&signature=abc"


def jpeg_bytes(size=(720, 1280), color=(180, 120, 140)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


class FakeResponse:
    def __init__(self, content, ctype="image/jpeg", status=200):
        self.content, self.status_code, self.headers = content, status, {"content-type": ctype}


class FakeClient:
    def __init__(self, response):
        self.response, self.urls = response, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url):
        self.urls.append(url)
        return self.response


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=True)
class ClientRepostTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.account = make_account(self.company, username="salaomaesefilhascarpina")
        self.account.granted_scopes = ["instagram_business_basic", "instagram_business_content_publish",
                                       "instagram_business_manage_messages"]
        self.account.save()
        self.http = FakeClient(FakeResponse(jpeg_bytes()))

    def mention(self, mid="m1", sender="777", url=CDN):
        with mock.patch("apps.reposts.services.httpx.Client", return_value=self.http), \
             mock.patch("apps.inbox.messaging.send_text", return_value={"message_id": "out"}) as send, \
             self.captureOnCommitCallbacks(execute=True):
            messaging.handle_incoming_message(self.account, sender, "", mid, username="cliente.linda",
                                              attachments=[{"file_url": url, "type": "story_mention"}])
        return send

    def reply(self, text, mid="r1", sender="777"):
        with mock.patch("apps.inbox.messaging.send_text", return_value={"message_id": "out2"}) as send, \
             self.captureOnCommitCallbacks(execute=True):
            messaging.handle_incoming_message(self.account, sender, text, mid)
        return send

    def test_marcacao_salva_midia_e_pede_autorizacao(self):
        send = self.mention()
        r = ClientRepost.objects.get()
        self.assertEqual(r.status, ClientRepost.REQUESTED)
        self.assertEqual(r.participant_username, "cliente.linda")
        self.assertIsNotNone(r.asset)
        self.assertEqual(r.asset.category, "fotografia")
        self.assertEqual(self.http.urls, [CDN])
        text = send.call_args[0][2]
        self.assertIn("@cliente.linda", text)
        self.assertIn("SIM", text)
        # webhook repetido não duplica
        self.mention()
        self.assertEqual(ClientRepost.objects.count(), 1)

    def test_sim_cria_story_de_repost_em_aprovacao(self):
        self.mention()
        send = self.reply("Sim, pode! 😍")
        r = ClientRepost.objects.get()
        self.assertEqual(r.status, ClientRepost.CREATED)
        pub = r.publication
        self.assertEqual(pub.post_type, PostType.STORY)
        self.assertEqual(pub.social_account, self.account)
        self.assertEqual(pub.status, PublicationStatus.AGUARDANDO_APROVACAO)
        self.assertIn("Sim, pode!", pub.internal_notes)
        art = pub.media_items.get().asset
        self.assertEqual((art.width, art.height), (1080, 1920))
        self.assertIn("Obrigada", send.call_args[0][2])

    def test_nao_recusa_e_nao_dispara_automacoes(self):
        AutoReplyRule.objects.create(company=self.company, name="X", keywords="nao", dm_text="Regra")
        self.mention()
        send = self.reply("não, obrigada")
        r = ClientRepost.objects.get()
        self.assertEqual(r.status, ClientRepost.DECLINED)
        self.assertIsNone(r.publication)
        self.assertEqual(send.call_count, 1)  # só a resposta de recusa, a automação não roda
        self.assertNotIn("Regra", send.call_args[0][2])

    def test_mensagem_qualquer_nao_conta_como_resposta(self):
        self.mention()
        self.reply("vocês abrem sábado?")
        self.assertEqual(ClientRepost.objects.get().status, ClientRepost.REQUESTED)

    def test_link_fora_da_meta_e_ignorado(self):
        self.mention(url="https://evil.example.com/x.jpg")
        r = ClientRepost.objects.get()
        self.assertEqual(self.http.urls, [])
        self.assertIsNone(r.asset)
        self.assertTrue(r.error)

    def test_classificacao_de_respostas(self):
        for t in ("sim", "SIM!!", "Pode sim", "claro", "autorizo", "👍", "ok"):
            self.assertEqual(services.classify_answer(t), "sim", t)
        for t in ("não", "Nao", "n", "não autorizo", "prefiro que não"):
            self.assertEqual(services.classify_answer(t), "nao", t)
        for t in ("qual o valor?", "", "simone aqui, quero agendar um horário para sábado de manhã cedinho por favor"):
            self.assertIsNone(services.classify_answer(t), t)

    def test_tela_e_acoes_manuais(self):
        cfg = services.settings_for(self.account)
        cfg.auto_request = False
        cfg.save()
        self.mention()
        r = ClientRepost.objects.get()
        self.assertEqual(r.status, ClientRepost.NEW)
        user = make_user("adm@a.com", self.company)
        self.client.login(email=user.email, password=PASSWORD)
        page = self.client.get(reverse("reposts:list"))
        self.assertContains(page, "@cliente.linda")
        self.assertContains(page, "Pedir autorização")
        with mock.patch("apps.inbox.messaging.send_text", return_value={"message_id": "x"}):
            self.client.post(reverse("reposts:action", args=[r.pk, "pedir"]))
        r.refresh_from_db()
        self.assertEqual(r.status, ClientRepost.REQUESTED)
        self.client.post(reverse("reposts:action", args=[r.pk, "autorizar"]))
        resp = self.client.post(reverse("reposts:action", args=[r.pk, "criar"]))
        r.refresh_from_db()
        self.assertEqual(r.status, ClientRepost.CREATED)
        self.assertRedirects(resp, reverse("publications:detail", args=[r.publication.uuid]), fetch_redirect_response=False)
        self.assertEqual(Conversation.objects.count(), 1)

    def test_aprovador_nao_age(self):
        self.mention()
        r = ClientRepost.objects.get()
        aprov = make_user("ap@a.com", self.company, role="APROVADOR")
        self.client.login(email=aprov.email, password=PASSWORD)
        self.assertEqual(self.client.post(reverse("reposts:action", args=[r.pk, "descartar"])).status_code, 403)
