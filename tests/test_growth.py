import json
import shutil
import subprocess
import tempfile
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.analytics.models import MediaInsight
from apps.api.models import ApiKey
from apps.growth import besttime, competitors, planner, report
from apps.growth.models import ApprovalLink, BioLink, BioPage, Competitor, ReportSettings
from apps.inbox import messaging
from apps.inbox.models import AutoReplyLog, AutoReplyRule, Conversation, DirectMessage, InstagramComment
from apps.media_library.models import MediaAsset
from apps.publications.models import PostType, Publication, PublicationStatus

from .factories import PASSWORD, make_account, make_company, make_image, make_publication, make_user


class AutomationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.company = make_company()
        self.account = make_account(self.company)
        self.account.granted_scopes = ["instagram_business_basic", "instagram_business_manage_messages",
                                       "instagram_business_manage_comments"]
        self.account.save()

    def test_palavra_chave_no_direct_responde_automaticamente(self):
        AutoReplyRule.objects.create(company=self.company, name="Barbearia", keywords="barbearia, barba",
                                     dm_text="Olá! Veja a demonstração: https://applanner.com.br")
        with mock.patch("apps.inbox.messaging.send_text", return_value={"message_id": "out1"}) as send:
            messaging.handle_incoming_message(self.account, "555", "Quero para minha BARBEARIA", "mid1")
            messaging.handle_incoming_message(self.account, "555", "Quero para minha BARBEARIA", "mid1")  # repetido
        send.assert_called_once()
        conv = Conversation.objects.get(participant_id="555")
        self.assertTrue(conv.window_open)
        self.assertEqual(DirectMessage.objects.filter(conversation=conv, automated=True).count(), 1)
        self.assertEqual(AutoReplyLog.objects.count(), 1)

    def test_sem_palavra_chave_nao_responde(self):
        AutoReplyRule.objects.create(company=self.company, name="X", keywords="preço", dm_text="R$")
        with mock.patch("apps.inbox.messaging.send_text") as send:
            messaging.handle_incoming_message(self.account, "555", "bom dia", "mid2")
        send.assert_not_called()

    def test_comentario_quero_envia_direct_privado(self):
        AutoReplyRule.objects.create(company=self.company, name="Quero", trigger=AutoReplyRule.TRIGGER_COMMENT,
                                     match=AutoReplyRule.MATCH_EXACT, keywords="quero", dm_text="Link: x",
                                     public_reply="Te mandei no direct!")
        c = InstagramComment.objects.create(company=self.company, social_account=self.account, comment_id="c9",
                                            media_id="m1", username="ana", text="QUERO")
        client = mock.Mock()
        with mock.patch("apps.inbox.messaging.send_text") as send, \
             mock.patch("apps.inbox.messaging.GraphClient.for_account", return_value=client):
            messaging.handle_comment(self.account, c)
        send.assert_called_once_with(self.account, None, "Link: x", comment_id="c9")
        client.post.assert_called_once_with("c9/replies", message="Te mandei no direct!")

    def test_resposta_fora_da_janela_bloqueada(self):
        conv = Conversation.objects.create(company=self.company, social_account=self.account, participant_id="1",
                                           last_inbound_at=timezone.now() - timedelta(days=2))
        with self.assertRaises(messaging.MessagingError):
            messaging.reply_in_conversation(conv, "oi")

    def test_paginas_de_mensagens_e_automacoes(self):
        user = make_user("adm@a.com", self.company)
        self.client.login(email=user.email, password=PASSWORD)
        self.assertEqual(self.client.get(reverse("inbox:messages")).status_code, 200)
        r = self.client.post(reverse("inbox:automations"), {"name": "Teste", "trigger": "DM", "match": "CONTEM",
                                                            "keywords": "oi", "dm_text": "Olá", "active": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(AutoReplyRule.objects.filter(name="Teste").exists())


class BestTimeTests(TestCase):
    def test_ranking_por_desempenho_real(self):
        company = make_company()
        acc = make_account(company)
        base = timezone.now().replace(hour=22, minute=0) - timedelta(days=60)  # 19h em Recife
        for i in range(10):
            MediaInsight.objects.create(company=company, social_account=acc, media_id=f"m{i}",
                                        posted_at=base + timedelta(days=7 * (i % 5)), likes=50 if i < 5 else 1,
                                        comments=1)
        data = besttime.analyze(company)
        self.assertTrue(data["enough"])
        self.assertEqual(data["top"][0]["hour"], 19)
        slots = besttime.next_slots(company, 3)
        self.assertEqual(len(slots), 3)
        self.assertTrue(all(s > timezone.now() for s in slots))

    def test_sem_dados_usa_referencia(self):
        company = make_company()
        self.assertFalse(besttime.analyze(company)["enough"])
        self.assertEqual(len(besttime.next_slots(company, 4)), 4)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ContentTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.account = make_account(self.company)
        self.user = make_user("adm@a.com", self.company)

    def test_planejamento_cria_posts_com_arte_na_fila(self):
        plan = json.dumps([
            {"formato": "carrossel", "tema": "Dicas", "titulo_arte": "3 dicas de agenda", "destaque": "agenda",
             "texto_arte": "Organize-se", "slides": [{"titulo": "Dica 1", "texto": "a"}, {"titulo": "Dica 2"}],
             "legenda": "Legenda", "hashtags": "#agenda"},
            {"formato": "story", "tema": "Teste", "titulo_arte": "Teste grátis", "legenda": ""}])
        with mock.patch("apps.growth.planner.ai.run", return_value="Aqui está:\n```json\n" + plan + "\n```"):
            pubs = planner.generate(self.company, self.user, "vender", 1)
        self.assertEqual(len(pubs), 2)
        self.assertEqual(pubs[0].post_type, PostType.CAROUSEL)
        self.assertEqual(pubs[0].media_items.count(), 3)
        self.assertEqual(pubs[0].status, PublicationStatus.AGUARDANDO_APROVACAO)
        self.assertIsNotNone(pubs[0].scheduled_at)
        self.assertFalse(pubs[0].is_ai_generated)

    def test_plano_invalido(self):
        with self.assertRaises(planner.PlanError):
            planner.parse_plan("sem json")

    def test_api_applanner_horarios_livres(self):
        _, key = ApiKey.generate(self.company, "applanner", ["read", "write"], self.user)
        r = self.client.post("/api/v1/integracoes/applanner/eventos/", data=json.dumps(
            {"tipo": "horarios_livres", "dados": {"horarios": ["14:00", "15:30"]}}), content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {key}")
        self.assertEqual(r.status_code, 201, r.content)
        pub = Publication.objects.get(uuid=r.json()["publicacao"])
        self.assertEqual(pub.post_type, PostType.STORY)
        self.assertEqual(pub.media_items.count(), 1)
        r = self.client.post("/api/v1/integracoes/applanner/eventos/", data=json.dumps(
            {"tipo": "horarios_livres", "dados": {}}), content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {key}")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.post("/api/v1/integracoes/applanner/eventos/", data="{}",
                                          content_type="application/json").status_code, 401)


class BioAndApprovalTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("adm@a.com", self.company)

    def test_bio_publica_conta_cliques(self):
        page = BioPage.objects.create(company=self.company, slug="minha", title="Minha marca")
        link = BioLink.objects.create(page=page, label="Agendar", url="https://applanner.com.br")
        r = self.client.get("/bio/minha/")
        self.assertContains(r, "Agendar")
        self.assertContains(r, "Perfil verificado · Axion Social")  # selo da plataforma, não da Meta
        r = self.client.get(f"/bio/minha/l/{link.pk}/")
        self.assertEqual(r["Location"], "https://applanner.com.br")
        link.refresh_from_db()
        page.refresh_from_db()
        self.assertEqual((link.clicks, page.views), (1, 1))

    def test_painel_bio_cria_pagina(self):
        self.client.login(email=self.user.email, password=PASSWORD)
        self.assertEqual(self.client.get(reverse("growth:bio")).status_code, 200)
        self.assertTrue(BioPage.objects.filter(company=self.company).exists())

    def test_bio_separada_por_conta_do_instagram(self):
        a1 = make_account(self.company, external_id="1", username="applannerbr")
        a2 = make_account(self.company, external_id="2", username="salaomaesefilhascarpina")
        self.client.login(email=self.user.email, password=PASSWORD)
        r = self.client.get(reverse("growth:bio"))
        self.assertContains(r, "@salaomaesefilhascarpina")
        p1 = BioPage.objects.get(company=self.company, social_account=a1)
        r = self.client.get(reverse("growth:bio") + f"?conta={a2.pk}")
        p2 = BioPage.objects.get(company=self.company, social_account=a2)
        self.assertNotEqual(p1.slug, p2.slug)
        self.assertEqual(r.context["page"], p2)
        self.client.post(reverse("growth:bio"), {"form": "link", "conta": a2.pk, "label": "Agendar no salão",
                                                 "url": "https://applanner.com.br", "icon": "calendar-check"})
        self.assertEqual(list(p2.links.values_list("label", flat=True)), ["Agendar no salão"])
        self.assertFalse(p1.links.exists())
        self.assertContains(self.client.get(f"/bio/{p2.slug}/"), "@salaomaesefilhascarpina")
        # sem ?conta= volta para a última conta escolhida
        self.assertEqual(self.client.get(reverse("growth:bio")).context["page"], p2)

    def test_bio_antiga_sem_conta_e_aproveitada(self):
        old = BioPage.objects.create(company=self.company, slug="antiga", title="Antiga")
        acc = make_account(self.company, username="loja")
        self.client.login(email=self.user.email, password=PASSWORD)
        self.assertEqual(self.client.get(reverse("growth:bio")).context["page"], old)
        old.refresh_from_db()
        self.assertEqual(old.social_account, acc)

    def test_aprovacao_por_link_sem_login(self):
        pub = make_publication(self.company, media=[make_image(self.company)],
                               status=PublicationStatus.AGUARDANDO_APROVACAO)
        link = ApprovalLink.objects.create(publication=pub, expires_at=None)
        url = f"/aprovar/{link.token}/"
        self.assertContains(self.client.get(url), "Aprovar")
        r = self.client.post(url, {"decision": "ALTERACAO", "name": "Cliente"})  # sem comentário
        pub.refresh_from_db()
        self.assertEqual(pub.status, PublicationStatus.AGUARDANDO_APROVACAO)
        self.client.post(url, {"decision": "APROVADO", "name": "Maria"})
        pub.refresh_from_db()
        self.assertEqual(pub.status, PublicationStatus.APROVADO)
        r = self.client.post(url, {"decision": "REPROVADO", "name": "X", "comment": "não"})  # já usado
        pub.refresh_from_db()
        self.assertEqual(pub.status, PublicationStatus.APROVADO)
        self.assertContains(r, "já foi respondida")
        self.assertEqual(self.client.get("/aprovar/invalido/").status_code, 404)

    def test_gerar_link_na_tela_da_publicacao(self):
        self.client.login(email=self.user.email, password=PASSWORD)
        pub = make_publication(self.company, status=PublicationStatus.AGUARDANDO_APROVACAO)
        r = self.client.post(reverse("growth:approval_link", args=[pub.uuid]), follow=True)
        self.assertContains(r, "/aprovar/")


class ReportAndCompetitorTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.account = make_account(self.company)
        self.user = make_user("adm@a.com", self.company)

    def test_pdf_e_envio(self):
        start, end = report.previous_month()
        MediaInsight.objects.create(company=self.company, social_account=self.account, media_id="m1",
                                    posted_at=timezone.make_aware(timezone.datetime(start.year, start.month, 3, 12)),
                                    likes=10, comments=2, caption="Post top")
        pdf = report.build_pdf(self.company, start, end)
        self.assertTrue(pdf.startswith(b"%PDF"))
        ReportSettings.objects.create(company=self.company, recipients="cliente@x.com", active=True)
        from apps.growth.tasks import send_monthly_reports

        self.assertEqual(send_monthly_reports(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.client.login(email=self.user.email, password=PASSWORD)
        r = self.client.get(reverse("growth:report") + "?baixar=1")
        self.assertEqual(r["Content-Type"], "application/pdf")

    def test_concorrente_business_discovery(self):
        now = timezone.now().strftime("%Y-%m-%dT%H:%M:%S+0000")
        client = mock.Mock()
        client.get.return_value = {"business_discovery": {
            "username": "rival", "followers_count": 1000, "media_count": 50,
            "media": {"data": [{"like_count": 30, "comments_count": 4, "timestamp": now},
                               {"like_count": 10, "comments_count": 0, "timestamp": now}]}}}
        comp = Competitor.objects.create(company=self.company, username="rival")
        with mock.patch("apps.growth.competitors.GraphClient.for_account", return_value=client):
            snap = competitors.fetch(comp)
        self.assertEqual((snap.followers, snap.posts_30d, snap.avg_likes), (1000, 2, 20.0))
        self.assertEqual(snap.engagement_rate, 2.2)

    def test_paginas_renderizam(self):
        self.client.login(email=self.user.email, password=PASSWORD)
        for name in ("growth:best_time", "growth:plan", "growth:integration", "growth:competitors",
                     "growth:reels", "publications:create"):
            with mock.patch("apps.growth.competitors.own_snapshot", return_value=None):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ReelsTests(TestCase):
    def test_gera_reels_vertical_com_capa(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg ausente")
        company = make_company()
        tmp = tempfile.mktemp(suffix=".mp4")
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30", "-f", "lavfi", "-i",
                        "sine=frequency=440", "-t", "6", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset",
                        "ultrafast", "-c:a", "aac", tmp], capture_output=True, check=True)
        asset = MediaAsset(company=company, original_name="video.mp4", kind=MediaAsset.KIND_VIDEO, size_bytes=1)
        with open(tmp, "rb") as fh:
            asset.file.save("video.mp4", ContentFile(fh.read()), save=False)
        asset.save()
        from apps.growth.reels import make_reel

        video, cover = make_reel(asset, None, start=1, end=5, title="Agenda cheia", subtitles=[(0, 2, "Olá!")],
                                 cover_at=1)
        self.assertEqual((video.width, video.height), (1080, 1920))
        self.assertAlmostEqual(video.duration_seconds, 4, delta=0.3)
        self.assertEqual(cover.kind, MediaAsset.KIND_IMAGE)


class ProfileAuditTests(TestCase):
    def setUp(self):
        self.company = make_company()
        make_account(self.company)
        self.user = make_user("adm@a.com", self.company)

    def _bd(self):
        now = timezone.now()
        media = [{"id": str(i), "caption": "Corte novo #barbearia" if i % 2 else "Agende pelo link! #corte #recife",
                  "like_count": 20 + i, "comments_count": 2, "media_type": "IMAGE" if i % 3 else "CAROUSEL_ALBUM",
                  "timestamp": (now - timedelta(days=5 * i + 2)).strftime("%Y-%m-%dT%H:%M:%S+0000"),
                  "permalink": f"https://instagram.com/p/{i}", "media_url": "https://cdn/x.jpg"} for i in range(12)]
        return {"business_discovery": {"username": "barbearia", "name": "Barbearia X", "biography": "Cortes",
                                       "followers_count": 2000, "media_count": 120, "media": {"data": media}}}

    def test_analise_completa_com_ia(self):
        from apps.growth.audit import run_audit
        from apps.growth.models import ProfileAudit

        client = mock.Mock()
        client.get.return_value = self._bd()
        audit = ProfileAudit.objects.create(company=self.company, created_by=self.user, username="barbearia")
        ai_text = "## Resumo executivo\nPerfil com **potencial**.\n- item\n## Como abordar o cliente\nOi João!"
        with mock.patch("apps.growth.audit.GraphClient.for_account", return_value=client), \
             mock.patch("apps.growth.audit.ai.run", return_value=ai_text) as run:
            run_audit(audit)
        audit.refresh_from_db()
        self.assertEqual(audit.status, "PRONTO")
        self.assertEqual(audit.metrics["analyzed"], 12)
        self.assertIn("Pouco uso de Reels", [f["title"] for f in audit.findings])
        self.assertIn("Sem link na bio", [f["title"] for f in audit.findings])
        self.assertLess(audit.score, 80)
        self.assertIn("barbearia", run.call_args.args[3])
        self.client.login(email=self.user.email, password=PASSWORD)
        r = self.client.get(reverse("growth:audit_detail", args=[audit.pk]))
        self.assertContains(r, "<strong>potencial</strong>")
        self.assertContains(r, "Oi João!")
        pdf = self.client.get(reverse("growth:audit_detail", args=[audit.pk]) + "?pdf=cliente")
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_perfil_pessoal_ou_inexistente(self):
        from apps.growth.audit import run_audit
        from apps.growth.models import ProfileAudit
        from apps.instagram.client import MetaAPIError

        client = mock.Mock()
        client.get.side_effect = MetaAPIError("Invalid user id")
        audit = ProfileAudit.objects.create(company=self.company, username="pessoal")
        with mock.patch("apps.growth.audit.GraphClient.for_account", return_value=client):
            run_audit(audit)
        self.assertEqual(audit.status, "ERRO")
        self.assertIn("comercial", audit.error)

    def test_formulario_aceita_link_e_arroba(self):
        from apps.growth.models import ProfileAudit

        self.client.login(email=self.user.email, password=PASSWORD)
        with mock.patch("apps.growth.tasks.profile_audit_task.delay"):
            self.client.post(reverse("growth:audits"), {"username": "https://www.instagram.com/Loja.Top/?hl=pt"})
            self.client.post(reverse("growth:audits"), {"username": "@outra_loja"})
        self.assertEqual(sorted(ProfileAudit.objects.values_list("username", flat=True)), ["loja.top", "outra_loja"])

    def test_markdown_escapa_html(self):
        from apps.growth.templatetags.growth_md import md_to_html

        self.assertNotIn("<script>", md_to_html("## Oi\n<script>x</script>"))


class ArteSemMarcaFixaTests(TestCase):
    def test_textos_padrao_vem_da_empresa(self):
        from apps.companies.models import Company
        from apps.growth.content import brand_defaults
        c = Company.objects.create(trade_name="Salão Exemplo", slug="salao-exemplo", website="https://www.salao.com.br/")
        d = brand_defaults(c)
        self.assertEqual(d["rodape"], "salao.com.br")
        self.assertNotIn("applanner", str(d).lower())


class ArteCoresDaMarcaTests(TestCase):
    def test_tema_usa_cores_da_empresa_com_contraste(self):
        from types import SimpleNamespace as N

        from apps.designer import render
        c = N(primary_color="#E63946", secondary_color="#F1FAEE", accent_color="#FFB703", dark_color="#1D1D1D",
              light_color="#FFFFFF", segment="Pizzaria")
        t = render.company_theme(c)
        self.assertEqual((t.accent, t.bg, t.tag), ("#FFB703", "#1D1D1D", "PIZZARIA"))
        claro = N(primary_color="#F4A6C1", secondary_color="#FFFFFF", accent_color="#F4A6C1", dark_color="#FDE2EC",
                  light_color="#FFFFFF", segment="")
        t2 = render.company_theme(claro)
        self.assertGreaterEqual(render._contrast(t2.text, t2.bg), 7)
        self.assertGreaterEqual(render._contrast(t2.accent, t2.bg), 3)
        self.assertEqual(render.company_theme(c, "barbearia"), render.THEMES["barbearia"])
