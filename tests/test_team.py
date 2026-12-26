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
