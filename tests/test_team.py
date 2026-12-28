import json
import subprocess
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.media_library.services import create_asset_from_bytes
from apps.publications.models import Publication
from apps.publications.models import PublicationStatus as S
from apps.team import brain, media, pipeline
from apps.team.models import BusinessBrief, CampaignPiece, TeamCampaign

from .factories import make_account, make_company, make_user

HOOKS = json.dumps({"ganchos": ["Seu cabelo pronto?", "Festa chegando?", "3 penteados em 1"]})
PACKAGE = json.dumps({
    "roteiro": [{"tela": "Seu cabelo pronto?", "narracao": "Seu cabelo está pronto?"},
                {"tela": "Penteados que duram", "narracao": "Duram a noite toda."},
                {"tela": "Agende já", "narracao": "Chama no WhatsApp."}],
    "legenda": "Agende seu horário! 💇‍♀️", "hashtags": "#salao #carpina",
    "carrossel": [{"titulo": "Seu cabelo pronto?", "texto": ""}, {"titulo": "Duram", "texto": "A noite toda"},
                  {"titulo": "Agende", "texto": "WhatsApp"}],
    "pagina": {"titulo": "Natal no Salão", "subtitulo": "Penteados para as festas", "beneficios": ["Duram", "Leves"],
               "chamada": "Quero agendar"},
    "anuncio": {"titulo": "Penteados de festa", "texto": "Agende já", "chamada": "Enviar mensagem"},
    "email": {"assunto": "Seu cabelo para as festas", "texto": "Oi!\n\nTemos horários.\n\nAbraço"},
})


def fake_ai(outputs):
    it = iter(outputs)
    return mock.patch("apps.artificial_intelligence.services.run", side_effect=lambda *a, **k: next(it))


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class TimeDeMarketingTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.company.whatsapp = "(81) 99999-0000"
        self.company.save()
        self.user = make_user("dono@e.com", self.company)
        self.account = make_account(self.company)
        self.client.force_login(self.user)

    def test_ficha_do_negocio(self):
        r = self.client.post(reverse("team:brief"), {
            "sells": "Penteados e escova", "buyers": "Mulheres, pelo WhatsApp", "assets": "Fotos de clientes",
            "voice_tone": "acolhedor", "voice_rhythm": "leve", "voice_words": "amiga", "forbidden": "preço no vídeo"})
        self.assertEqual(r.status_code, 302)
        b = BusinessBrief.objects.get(company=self.company)
        self.assertTrue(b.complete)
        self.assertIn("NUNCA dizer: preço no vídeo", b.as_prompt())
        self.assertContains(self.client.get(reverse("team:home")), "Seu time de marketing")

    def test_json_da_ia(self):
        self.assertEqual(brain._json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(brain._json('Claro! {"ganchos": ["x"]} pronto'), {"ganchos": ["x"]})
        with self.assertRaises(brain.TeamError):
            brain._json("sem json")

    def test_espiao_ordena_campeoes(self):
        from apps.growth.models import Competitor

        Competitor.objects.create(company=self.company, username="rival")
        resp = {"business_discovery": {"username": "rival", "followers_count": 1000, "media": {"data": [
            {"id": "1", "like_count": 10, "comments_count": 1, "timestamp": "2026-12-20T10:00:00+0000",
             "permalink": "https://x/1", "media_type": "IMAGE", "caption": "a"},
            {"id": "2", "like_count": 300, "comments_count": 40, "timestamp": "2026-12-21T10:00:00+0000",
             "permalink": "https://x/2", "media_product_type": "REELS", "caption": "b"}]}}}
        camp = TeamCampaign.objects.create(company=self.company, title="Natal", goal="vender", social_account=self.account)
        with mock.patch("apps.instagram.client.GraphClient.get", return_value=resp):
            top = brain.find_champions(camp)
        self.assertEqual(top[0]["permalink"], "https://x/2")
        self.assertTrue(top[0]["champion"])
        self.assertEqual(top[0]["rate"], 38.0)

    def test_fluxo_completo_ate_agendar(self):
        with mock.patch("apps.team.brain.find_champions", return_value=[]), fake_ai([HOOKS]):
            r = self.client.post(reverse("team:campaign_new"), {"title": "Natal", "goal": "Encher a agenda",
                                                                "social_account": self.account.pk})
        camp = TeamCampaign.objects.get()
        self.assertRedirects(r, reverse("team:campaign", args=[camp.pk]), fetch_redirect_response=False)
        self.assertEqual(len(camp.hooks), 3)
        self.assertEqual(camp.stage, "roteiro")
        produced = []
        with fake_ai([PACKAGE]), mock.patch("apps.team.pipeline.produce",
                                            side_effect=lambda piece, user, **o: produced.append(piece.kind)):
            self.client.post(reverse("team:campaign_action", args=[camp.pk, "escolher"]), {"hook": "1"})
        camp.refresh_from_db()
        self.assertEqual(camp.hook, "Festa chegando?")
        self.assertEqual(len(camp.texts["roteiro"]), 3)
        self.assertEqual(set(produced), {"motion", "carrossel", "post"})
        kinds = dict(camp.pieces.values_list("kind", "status"))
        self.assertEqual(kinds["email"], "pronto")
        self.assertEqual(kinds["motion"], "pendente")
        page = self.client.get(reverse("team:campaign", args=[camp.pk]))
        self.assertContains(page, "Pronto pra publicar")
        self.assertContains(page, "Festa chegando?")

        # carrossel pronto -> aprovar vira publicação agendada no melhor horário
        car = camp.pieces.get(kind="carrossel")
        imgs = media.render_carousel(camp, self.user)
        car.assets.set(imgs)
        car.data = {"images": [a.pk for a in imgs]}
        car.mark(CampaignPiece.Status.PRONTO)
        r = self.client.post(reverse("team:piece_action", args=[car.pk, "aprovar"]))
        car.refresh_from_db()
        self.assertEqual(car.status, "aprovado")
        pub = car.publication
        self.assertEqual(pub.post_type, "CARROSSEL")
        self.assertEqual(pub.status, S.AGENDADO)
        self.assertEqual(pub.media_items.count(), 3)
        self.assertIn("#salao", pub.hashtags)

        # página: prévia só para quem é da empresa; aprovada, fica pública
        url = f"/c/{camp.page_slug}/"
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.user)
        pag = camp.pieces.get(kind="pagina")
        self.client.post(reverse("team:piece_action", args=[pag.pk, "aprovar"]))
        self.client.logout()
        r = self.client.get(url)
        self.assertContains(r, "Natal no Salão")
        self.assertContains(r, "wa.me/5581999990000")

    def test_ajuste_e_estagio(self):
        camp = TeamCampaign.objects.create(company=self.company, title="X", goal="y", stage="producao",
                                           texts=json.loads(PACKAGE))
        pipeline.create_pieces(camp)
        camp.refresh_from_db()
        self.assertEqual(camp.stage, "aprovacao")
        email = camp.pieces.get(kind="email")
        self.client.post(reverse("team:piece_action", args=[email.pk, "ajustar"]), {"feedback": "mais curto"})
        email.refresh_from_db()
        self.assertEqual(email.status, "ajustar")
        self.assertEqual(email.feedback, "mais curto")

    def test_comercial_e_ti(self):
        from apps.inbox.models import InstagramComment

        c = InstagramComment.objects.create(company=self.company, social_account=self.account, comment_id="c1",
                                            text="Quanto custa a escova?", username="ana")
        self.assertContains(self.client.get(reverse("team:comercial")), "Quanto custa")
        with fake_ai([json.dumps({"resposta": "Oi, Ana! Te chamo no direct 💛"})]):
            r = self.client.post(reverse("team:suggest_reply", args=[c.pk]))
        self.assertEqual(r.json()["reply"], "Oi, Ana! Te chamo no direct 💛")
        self.assertContains(self.client.get(reverse("team:ti")), "Instagram conectado")

    def test_outra_empresa_nao_ve_campanha(self):
        camp = TeamCampaign.objects.create(company=self.company, title="X", goal="y")
        other = make_company(slug="outra")
        self.client.force_login(make_user("o@e.com", other))
        self.assertEqual(self.client.get(reverse("team:campaign", args=[camp.pk])).status_code, 404)


@override_settings(TEAM_LOCAL_AI=False)
class MidiaDoTimeTests(TestCase):
    def test_motion_e_editor(self):
        company = make_company()
        camp = TeamCampaign.objects.create(company=company, title="Natal", goal="agenda", hooks=["Pronta?"],
                                           chosen_hook=0, texts=json.loads(PACKAGE))
        with mock.patch("apps.team.media.speak", return_value=None):
            video, cover, info = media.render_motion(camp, None)
        self.assertTrue(video.is_video)
        self.assertGreater(info["duration"], 7)
        src = "/tmp/axion-team-raw.mp4"
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=8:r=30", "-f", "lavfi", "-i",
                        "aevalsrc='0.5*sin(2*PI*220*t)*between(mod(t,4),0,2.2)':s=44100:d=8", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", src], capture_output=True, check=True)
        with open(src, "rb") as fh:
            raw = create_asset_from_bytes(company, fh.read(), "raw.mp4", None, category="geral")
        raw.refresh_from_db()
        edited, _, info = media.auto_edit(camp, raw, None, captions=True)
        self.assertGreaterEqual(info["segments"], 2)
        self.assertGreater(info["silence_removed"], 2)
        self.assertLess(info["duration"], 7)
        self.assertFalse(info["captions_available"])  # sem OpenAI configurada

    def test_legendas_agrupadas(self):
        words = [(0, .3, "Oi"), (.3, .6, "tudo"), (.6, .9, "bem?"), (1, 1.2, "Hoje"), (1.2, 1.5, "tem"),
                 (1.5, 1.8, "promo"), (1.8, 2.0, "boa"), (2.0, 2.2, "demais")]
        caps = media.group_words(words)
        self.assertEqual(caps[0][2], "Oi tudo bem?")
        self.assertTrue(all(len(c[2].split()) <= 4 for c in caps))
        Publication  # noqa: B018 — import usado nos outros testes


@override_settings(TEAM_LOCAL_AI=True)
class IALocalTests(TestCase):
    """Whisper e Piper no próprio servidor quando não há OpenAI."""

    def test_legenda_e_voz_locais(self):
        import wave
        from types import SimpleNamespace

        from apps.team import local_ai

        company = make_company()
        seg = SimpleNamespace(words=[SimpleNamespace(word=" Oi", start=0.0, end=0.4),
                                     SimpleNamespace(word=" gente", start=0.4, end=0.9)])
        fake_model = SimpleNamespace(transcribe=lambda *a, **k: (iter([seg]), None))
        with mock.patch.object(local_ai, "_whisper_model", return_value=fake_model):
            self.assertEqual(media.transcribe(company, "/tmp/x.mp3"), [(0.0, 0.4, "Oi"), (0.4, 0.9, "gente")])

        def synth(text, wf):
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(22050)
            wf.writeframes(b"\x00\x10" * 22050)

        with mock.patch.object(local_ai, "_piper_voice", return_value=SimpleNamespace(synthesize_wav=synth)):
            dur = media.speak(company, "Olá, tudo bem?", "/tmp/axion-voz-teste.mp3")
        self.assertAlmostEqual(dur, 1.0, delta=0.15)
        with override_settings(TEAM_LOCAL_AI=False):
            self.assertIsNone(local_ai.transcribe("/tmp/x.mp3"))
            self.assertFalse(local_ai.speak("oi", "/tmp/x.wav"))
        wave  # noqa: B018

    def test_cara_da_ti_mostra_servidor(self):
        company = make_company()
        user = make_user("ti@e.com", company)
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("team:ti")), "Whisper rodando no próprio servidor")


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class ComercialEPaginaTests(TestCase):
    def setUp(self):
        from apps.artificial_intelligence.models import AIProviderConfig

        self.company = make_company()
        self.user = make_user("dono@e.com", self.company)
        self.account = make_account(self.company)
        AIProviderConfig.objects.create(company=None, provider="ollama", base_url="http://ollama:11434",
                                        model="qwen2.5:3b", is_default=True)
        self.client.force_login(self.user)

    def _conv(self):
        from django.utils import timezone

        from apps.inbox.models import Conversation, DirectMessage

        conv = Conversation.objects.create(company=self.company, social_account=self.account, participant_id="99",
                                           participant_username="ana", last_inbound_at=timezone.now())
        DirectMessage.objects.create(conversation=conv, text="Vocês abrem sábado?", from_me=False)
        return conv

    def test_direct_rascunho_e_envio(self):
        from apps.team.models import SalesDraft

        conv = self._conv()
        captured = {}

        def fake_run(company, user, feature, prompt, **k):
            captured["prompt"] = prompt
            return json.dumps({"resposta": "Abrimos sim, das 8h às 14h! Quer agendar?"})

        with mock.patch("apps.artificial_intelligence.services.run", side_effect=fake_run):
            self.client.post(reverse("team:comercial_action", args=["rascunho", conv.pk]))
        self.assertIn("Vocês abrem sábado?", captured["prompt"])  # IA local: pode ler a conversa
        draft = SalesDraft.objects.get(conversation=conv)
        page = self.client.get(reverse("team:comercial") + "?aba=direct")
        self.assertContains(page, "Abrimos sim")
        with mock.patch("apps.inbox.messaging.send_text", return_value={"message_id": "m1"}) as send:
            self.client.post(reverse("team:comercial_action", args=["enviar", draft.pk]),
                             {"text": "Abrimos sim! Quer agendar?"})
        send.assert_called_once()
        draft.refresh_from_db()
        self.assertEqual(draft.status, "enviada")
        self.assertEqual(conv.messages.filter(from_me=True).count(), 1)
        self.assertNotContains(self.client.get(reverse("team:comercial") + "?aba=direct"), "Abrimos sim")

    def test_provedor_externo_nao_le_mensagem(self):
        from apps.artificial_intelligence.models import AIProviderConfig

        AIProviderConfig.objects.create(company=self.company, provider="openai", api_key="x", model="gpt")
        conv = self._conv()
        captured = {}

        def fake_run(company, user, feature, prompt, **k):
            captured["prompt"] = prompt
            return json.dumps({"resposta": "Oi! Obrigado pelo contato, como posso ajudar?"})

        with mock.patch("apps.artificial_intelligence.services.run", side_effect=fake_run):
            from apps.team import sales

            sales.draft_conversation(conv)
        self.assertNotIn("sábado", captured["prompt"])

    def test_preparo_automatico_no_webhook(self):
        from apps.inbox.messaging import handle_incoming_message
        from apps.team.models import BusinessBrief, SalesDraft

        BusinessBrief.objects.create(company=self.company, auto_drafts=True)
        with mock.patch("apps.artificial_intelligence.services.run",
                        return_value=json.dumps({"resposta": "Oi! Te ajudo sim."})), \
                self.captureOnCommitCallbacks(execute=True):
            handle_incoming_message(self.account, "77", "Qual o valor?", "mid-1", username="bia")
        self.assertEqual(SalesDraft.objects.get().text, "Oi! Te ajudo sim.")
        self.assertEqual(SalesDraft.objects.get().status, "pronta")  # nunca envia sozinho

    def test_formulario_da_pagina(self):
        from apps.team.models import CampaignLead

        camp = TeamCampaign.objects.create(company=self.company, title="Natal", goal="agenda",
                                           texts={"pagina": {"titulo": "Natal no Salão"}})
        url = f"/c/{camp.page_slug}/"
        r = self.client.post(url, {"name": "Ana", "phone": "81999990000", "accept": "on"})
        self.assertContains(r, "prévia")  # não publicada: não recebe contato
        camp.page_published = True
        camp.save()
        self.client.logout()
        self.assertContains(self.client.get(url), "Quero ser contatado")
        r = self.client.post(url, {"name": "Ana", "phone": "123", "accept": "on"})
        self.assertContains(r, "Informe um WhatsApp com DDD")
        r = self.client.post(url, {"name": "Ana", "phone": "(81) 99999-0000", "accept": "on", "message": "Oi"})
        self.assertRedirects(r, url + "?enviado=1#contato", fetch_redirect_response=False)
        lead = CampaignLead.objects.get()
        self.assertEqual((lead.campaign, lead.company, lead.consent), (camp, self.company, True))
        self.assertEqual(lead.whatsapp_url, "https://wa.me/5581999990000")
        self.client.post(url, {"name": "Robô", "phone": "81999990000", "accept": "on", "website": "spam"})
        self.assertEqual(CampaignLead.objects.count(), 1)  # campo-isca
        self.client.force_login(self.user)
        page = self.client.get(reverse("team:comercial") + "?aba=contatos")
        self.assertContains(page, "Ana")
        self.client.post(reverse("team:comercial_action", args=["contato", lead.pk]), {"status": "cliente"})
        lead.refresh_from_db()
        self.assertEqual(lead.status, "cliente")
        csv = self.client.get(reverse("team:leads_csv"))
        self.assertIn("Ana", csv.content.decode())

    def test_trafego_sugere_impulsionar(self):
        from apps.ads.models import AdAccount, AdsConnection

        AdsConnection.objects.create(company=self.company, access_token="t")
        AdAccount.objects.create(company=self.company, act_id="act_1", name="Conta", is_active=True,
                                 social_account=self.account)
        camp = TeamCampaign.objects.create(company=self.company, title="Natal", goal="mais seguidores no perfil",
                                           texts=json.loads(PACKAGE))
        pub = Publication.objects.create(company=self.company, social_account=self.account, post_type="REELS",
                                         status=S.PUBLICADO, external_id="1799", caption="x")
        CampaignPiece.objects.create(campaign=camp, kind="motion", status="aprovado", publication=pub)
        page = self.client.get(reverse("team:campaign", args=[camp.pk]))
        self.assertContains(page, reverse("ads:boost", args=["1799"]) + "?objective=OUTCOME_TRAFFIC")
        r = self.client.get(reverse("ads:boost", args=["1799"]) + "?objective=OUTCOME_TRAFFIC&daily_budget=15&days=7")
        self.assertEqual(r.context["form"]["objective"].value(), "OUTCOME_TRAFFIC")


class FichaPorContaTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("dono@e.com", self.company)
        self.loja = make_account(self.company, external_id="1", username="loja")
        self.salao = make_account(self.company, external_id="2", username="salao")
        self.client.force_login(self.user)

    def _post(self, conta, sells):
        return self.client.post(reverse("team:brief"), {"conta": conta, "sells": sells, "buyers": "WhatsApp",
                                                        "assets": "fotos", "voice_tone": "leve", "forbidden": "-"})

    def test_ficha_geral_e_por_conta(self):
        self._post("", "Roupas")
        self._post(str(self.salao.pk), "Penteados")
        self.assertEqual(brain.brief_of(self.company).sells, "Roupas")
        self.assertEqual(brain.brief_of(self.company, self.loja).sells, "Roupas")  # sem ficha própria: geral
        self.assertEqual(brain.brief_of(self.company, self.salao).sells, "Penteados")
        page = self.client.get(reverse("team:brief"))
        self.assertContains(page, "@salao · ficha própria")
        self.assertContains(page, "@loja · usa a geral")
        r = self.client.get(reverse("team:brief") + f"?conta={self.loja.pk}&copiar=1")
        self.assertContains(r, "Roupas")  # começa copiando a geral

        # a campanha da conta usa a ficha dela
        camp = TeamCampaign.objects.create(company=self.company, title="Natal", goal="agenda",
                                           social_account=self.salao)
        seen = {}

        def fake_run(company, user, feature, prompt, **k):
            seen["prompt"] = prompt
            return HOOKS

        with mock.patch("apps.artificial_intelligence.services.run", side_effect=fake_run):
            brain.write_hooks(camp, self.user)
        self.assertIn("Penteados", seen["prompt"])
        self.assertNotIn("Roupas", seen["prompt"])
        self.assertContains(self.client.get(reverse("team:campaign", args=[camp.pk])), "ficha própria da conta")

        self.client.post(reverse("team:brief"), {"conta": str(self.salao.pk), "remover": "1"})
        self.assertEqual(brain.brief_of(self.company, self.salao).sells, "Roupas")

    def test_espiao_usa_concorrentes_da_conta(self):
        from apps.growth.models import Competitor

        Competitor.objects.create(company=self.company, username="rival_salao", social_account=self.salao)
        Competitor.objects.create(company=self.company, username="rival_loja", social_account=self.loja)
        Competitor.objects.create(company=self.company, username="rival_geral")
        camp = TeamCampaign.objects.create(company=self.company, title="X", goal="y", social_account=self.salao)
        asked = []

        def fake_get(path, **params):
            asked.append(params.get("fields", ""))
            return {"business_discovery": {"followers_count": 10, "media": {"data": []}}}

        with mock.patch("apps.instagram.client.GraphClient.get", side_effect=fake_get):
            brain.find_champions(camp)
        joined = " ".join(asked)
        self.assertIn("rival_salao", joined)
        self.assertIn("rival_geral", joined)
        self.assertNotIn("rival_loja", joined)

        r = self.client.post(reverse("growth:competitors"), {"set_account": Competitor.objects.get(
            username="rival_geral").pk, "social_account": self.loja.pk})
        self.assertEqual(Competitor.objects.get(username="rival_geral").social_account, self.loja)
        r  # noqa: B018


class MidiaNasTelasTests(TestCase):
    """Nenhuma tela pode apontar para /_media_interna/ (não é servido publicamente)."""

    def test_campanha_pagina_publica_e_logo(self):
        from django.core.files.base import ContentFile

        from tests.factories import make_image

        company = make_company()
        company.logo.save("logo.png", ContentFile(b"\x89PNG\r\n\x1a\nfake"), save=True)
        user = make_user("dono@e.com", company)
        img = make_image(company)
        camp = TeamCampaign.objects.create(company=company, title="Natal", goal="g", page_published=True,
                                           texts={"pagina": {"titulo": "Natal"}})
        car = CampaignPiece.objects.create(campaign=camp, kind="carrossel", status="pronto")
        car.assets.set([img])
        self.client.force_login(user)
        page = self.client.get(reverse("team:campaign", args=[camp.pk])).content.decode()
        self.assertNotIn("/_media_interna/", page)
        self.assertIn(reverse("media_library:file", args=[img.uuid, "original"]), page)
        self.client.logout()
        public = self.client.get(f"/c/{camp.page_slug}/").content.decode()
        self.assertNotIn("/_media_interna/", public)
        self.assertIn("/midias/publico/", public)
        self.assertIn(f"/marca/{company.slug}/logo/", public)
        r = self.client.get(f"/marca/{company.slug}/logo/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "image/png")
        self.assertEqual(self.client.get("/marca/nao-existe/logo/").status_code, 404)


class EmojiNasArtesTests(TestCase):
    def test_emoji_colorido_e_quebra_de_linha(self):
        from PIL import Image, ImageDraw

        from apps.core import emoji_text as emoji

        self.assertEqual(emoji.without_emoji("Oi 👋🏽 tudo bem? 🇧🇷"), "Oi tudo bem?")
        self.assertEqual([e for e, _ in emoji.split("a👨‍👩‍👧b")], [False, True, False])
        im = Image.new("RGB", (400, 120), (255, 255, 255))
        d = ImageDraw.Draw(im)
        f = media._font(48)
        emoji.text(d, (10, 30), "Oi 💜", f, fill=(0, 0, 0))
        if emoji._emoji_font():
            # o coração roxo aparece colorido (não um quadradinho preto)
            px = [im.getpixel((x, y)) for x in range(60, 400, 3) for y in range(30, 100, 3)]
            self.assertTrue(any(p[2] > 150 and p[0] < 200 and p[1] < 120 for p in px))
        self.assertGreater(emoji.length(d, "Oi 💜", f), d.textlength("Oi ", font=f))

    def test_legenda_do_video_sem_emoji(self):
        self.assertNotIn("🔥", media._ass_text("Promo 🔥 hoje"))
