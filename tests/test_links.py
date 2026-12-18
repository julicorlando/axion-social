import hashlib
import hmac
import json
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.links import mercadopago as mp
from apps.links.models import LinkAd, LinkItem, LinkProfile, LinksSettings, LinkSubscription
from apps.links.tasks import links_daily_maintenance

from .factories import PASSWORD, make_company, make_user


class FakeResp:
    def __init__(self, data, status=200):
        self._d, self.status_code = data, status

    def json(self):
        return self._d


class FakeMP:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, *a, **kw):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def request(self, method, path, **kw):
        self.calls.append((method, path, kw.get("json")))
        return FakeResp(self.routes[(method, path)])


def signup(client, slug="anaclara", email="ana@exemplo.com"):
    return client.post(reverse("links:signup"), {"full_name": "Ana Clara", "email": email, "password": "Senha-forte-123",
                                                 "slug": slug, "accept": "on"})


class SignupAndPageTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_cadastro_cria_pagina_e_entra_no_painel(self):
        r = signup(self.client)
        self.assertRedirects(r, reverse("links:panel"), fetch_redirect_response=False)
        p = LinkProfile.objects.get(slug="anaclara")
        self.assertEqual(p.plan, LinkProfile.PLAN_FREE)
        self.assertEqual(len(mail.outbox), 1)  # confirmação de e-mail
        self.assertEqual(self.client.get(reverse("links:panel")).status_code, 200)
        # usuário só do link na bio não cai na tela "sem empresa"
        self.assertRedirects(self.client.get(reverse("companies:none")), reverse("links:panel"))

    def test_enderecos_invalidos_ou_reservados(self):
        for slug in ("admin", "ab", "Com Espaço", "painel"):
            r = signup(self.client, slug=slug, email=f"{len(slug)}x@a.com")
            self.assertEqual(r.status_code, 200, slug)
        signup(self.client, slug="maria")
        self.client.logout()
        r = signup(self.client, slug="maria", email="outra@a.com")
        self.assertContains(r, "já está em uso")

    def test_cadastro_fechado_pelo_master(self):
        cfg = LinksSettings.get()
        cfg.signup_open = False
        cfg.save()
        self.assertEqual(self.client.get(reverse("links:signup")).status_code, 403)

    def test_painel_adiciona_link_e_pagina_publica_conta_cliques(self):
        signup(self.client)
        self.client.post(reverse("links:panel"), {"form": "link", "label": "Agendar", "url": "applanner.com.br",
                                                  "icon": "calendar-check"})
        item = LinkItem.objects.get()
        self.assertEqual(item.url, "https://applanner.com.br")
        self.assertContains(self.client.get("/l/anaclara/"), "Agendar")
        r = self.client.get(f"/l/anaclara/ir/{item.pk}/")
        self.assertEqual(r["Location"], "https://applanner.com.br")
        item.refresh_from_db()
        self.assertEqual(item.clicks, 1)

    def test_link_javascript_recusado(self):
        signup(self.client)
        self.client.post(reverse("links:panel"), {"form": "link", "label": "X", "url": "javascript:alert(1)", "icon": "link"})
        self.assertFalse(LinkItem.objects.exists())

    def test_anuncios_so_no_gratis(self):
        signup(self.client)
        p = LinkProfile.objects.get()
        for i in range(4):
            LinkItem.objects.create(profile=p, label=f"Link {i}", url="https://a.com", position=i)
        ad = LinkAd.objects.create(name="Loja", title="Promoção da Loja X", url="https://loja.com",
                                   placement=LinkAd.PLACE_BETWEEN)
        r = self.client.get("/l/anaclara/")
        self.assertContains(r, "Promoção da Loja X")
        self.assertContains(r, "Crie seu link na bio grátis")
        ad.refresh_from_db()
        self.assertEqual(ad.impressions, 1)
        self.assertEqual(self.client.get(f"/l/anuncio/{ad.pk}/")["Location"], "https://loja.com")
        p.plan, p.premium_until = LinkProfile.PLAN_PREMIUM, timezone.now() + timedelta(days=10)
        p.save()
        r = self.client.get("/l/anaclara/")
        self.assertNotContains(r, "Promoção da Loja X")
        self.assertNotContains(r, "Crie seu link na bio grátis")

    def test_anuncio_fora_do_periodo_nao_aparece(self):
        signup(self.client)
        LinkAd.objects.create(name="Velho", title="Acabou", url="https://x.com", placement=LinkAd.PLACE_TOP,
                              ends_at=timezone.now() - timedelta(days=1))
        self.assertNotContains(self.client.get("/l/anaclara/"), "Acabou")

    def test_pagina_suspensa(self):
        signup(self.client)
        LinkProfile.objects.update(is_suspended=True)
        self.assertEqual(self.client.get("/l/anaclara/").status_code, 404)

    def test_landing_tem_chamada(self):
        r = self.client.get("/")
        self.assertContains(r, "Crie seu link na bio gratuitamente")
        self.assertContains(r, reverse("links:signup"))


class MasterTests(TestCase):
    def setUp(self):
        cache.clear()
        self.master = get_user_model().objects.create_user(email="master@a.com", password=PASSWORD, full_name="M",
                                                           is_master=True)
        self.normal = make_user("adm@a.com", make_company())

    def test_area_master_restrita(self):
        self.client.login(email=self.normal.email, password=PASSWORD)
        self.assertEqual(self.client.get(reverse("links:master")).status_code, 403)
        self.client.login(email=self.master.email, password=PASSWORD)
        self.assertEqual(self.client.get(reverse("links:master")).status_code, 200)

    def test_master_cria_anuncio_e_configura_mercado_pago(self):
        self.client.login(email=self.master.email, password=PASSWORD)
        r = self.client.post(reverse("links:master_ads"), {"name": "A", "title": "T", "url": "https://x.com", "cta": "Ver",
                                                          "placement": "TOPO", "weight": 2, "active": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(LinkAd.objects.count(), 1)
        self.client.post(reverse("links:master_settings"), {"signup_open": "on", "premium_price": "49.90", "ad_every": 3,
                                                           "grace_days": 3, "mp_access_token": "APP_USR-1",
                                                           "mp_webhook_secret": "seg"})
        self.client.post(reverse("links:master_settings"), {"signup_open": "on", "premium_price": "39.90", "ad_every": 3,
                                                           "grace_days": 3, "mp_access_token": "", "mp_webhook_secret": ""})
        cfg = LinksSettings.get()
        self.assertEqual((cfg.mp_access_token, cfg.mp_webhook_secret, str(cfg.premium_price)), ("APP_USR-1", "seg", "39.90"))

    def test_master_concede_premium_manual(self):
        signup(self.client)
        p = LinkProfile.objects.get()
        self.client.login(email=self.master.email, password=PASSWORD)
        self.client.post(reverse("links:master_profile", args=[p.pk]), {"plan": "PREMIUM", "premium_manual": "on"})
        p.refresh_from_db()
        self.assertTrue(p.is_premium)


class MercadoPagoTests(TestCase):
    def setUp(self):
        cache.clear()
        cfg = LinksSettings.get()
        cfg.mp_access_token, cfg.mp_webhook_secret = "APP_USR-x", ""
        cfg.save()
        signup(self.client)
        self.profile = LinkProfile.objects.get()

    def test_assinar_redireciona_para_checkout(self):
        fake = FakeMP({("POST", "/preapproval"): {"id": "pre1", "status": "pending",
                                                  "init_point": "https://www.mercadopago.com.br/subscriptions/checkout?preapproval_id=pre1"}})
        with mock.patch("apps.links.mercadopago.httpx.Client", fake):
            r = self.client.post(reverse("links:premium"), {"op": "assinar"})
        self.assertTrue(r["Location"].startswith("https://www.mercadopago.com.br/"))
        body = fake.calls[0][2]
        self.assertEqual(body["auto_recurring"]["transaction_amount"], 49.9)
        self.assertEqual(body["external_reference"], f"links:{self.profile.pk}")
        self.assertEqual(LinkSubscription.objects.get().status, "pending")

    def _webhook(self, kind, data_id, routes, headers=None):
        with mock.patch("apps.links.mercadopago.httpx.Client", FakeMP(routes)):
            return self.client.post(reverse("links:mp_webhook"), json.dumps({"type": kind, "data": {"id": data_id}}),
                                    content_type="application/json", **(headers or {}))

    def test_webhook_autoriza_e_cancela(self):
        LinkSubscription.objects.create(profile=self.profile, preapproval_id="pre1", amount=49.9)
        nxt = (timezone.now() + timedelta(days=30)).isoformat()
        r = self._webhook("subscription_preapproval", "pre1", {("GET", "/preapproval/pre1"): {
            "id": "pre1", "status": "authorized", "next_payment_date": nxt, "external_reference": f"links:{self.profile.pk}"}})
        self.assertEqual(r.status_code, 200)
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.is_premium)
        self._webhook("subscription_authorized_payment", "pay1", {("GET", "/authorized_payments/pay1"): {
            "id": "pay1", "preapproval_id": "pre1", "transaction_amount": 49.9, "payment": {"status": "approved"}}})
        self.assertEqual(LinkSubscription.objects.get().payments.count(), 1)
        self._webhook("subscription_preapproval", "pre1", {("GET", "/preapproval/pre1"): {
            "id": "pre1", "status": "cancelled", "next_payment_date": nxt}})
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.is_premium)  # mantém até o fim do período pago
        self.profile.premium_until = timezone.now() - timedelta(minutes=1)
        self.profile.save()
        with mock.patch("apps.links.mercadopago.httpx.Client", FakeMP({("GET", "/preapproval/pre1"): {
                "id": "pre1", "status": "cancelled"}})):
            links_daily_maintenance()
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.plan, LinkProfile.PLAN_FREE)

    def test_webhook_com_assinatura_secreta(self):
        cfg = LinksSettings.get()
        cfg.mp_webhook_secret = "segredo"
        cfg.save()
        LinkSubscription.objects.create(profile=self.profile, preapproval_id="pre9", amount=49.9)
        routes = {("GET", "/preapproval/pre9"): {"id": "pre9", "status": "authorized"}}
        self.assertEqual(self._webhook("subscription_preapproval", "pre9", routes).status_code, 401)
        manifest = "id:pre9;request-id:req-1;ts:1700000000;"
        sig = hmac.new(b"segredo", manifest.encode(), hashlib.sha256).hexdigest()
        r = self._webhook("subscription_preapproval", "pre9", routes,
                          {"HTTP_X_SIGNATURE": f"ts=1700000000,v1={sig}", "HTTP_X_REQUEST_ID": "req-1"})
        self.assertEqual(r.status_code, 200)

    def test_premium_manual_nao_e_alterado_pelo_mercado_pago(self):
        self.profile.plan, self.profile.premium_manual = LinkProfile.PLAN_PREMIUM, True
        self.profile.save()
        sub = LinkSubscription.objects.create(profile=self.profile, preapproval_id="pre2", amount=49.9)
        mp.apply_preapproval({"id": sub.preapproval_id, "status": "cancelled"})
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.is_premium)


def gif_upload(name="anim.gif", frames=6, size=(1400, 700)):
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    imgs = [Image.new("RGB", size, (i * 40 % 255, 80, 160)) for i in range(frames)]
    buf = io.BytesIO()
    imgs[0].save(buf, "GIF", save_all=True, append_images=imgs[1:], duration=90, loop=0)
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/gif")


class GifAndVerifiedTests(TestCase):
    def setUp(self):
        cache.clear()
        signup(self.client)
        self.profile = LinkProfile.objects.get()

    def test_gif_animado_no_link_e_na_foto(self):
        from PIL import Image

        self.client.post(reverse("links:panel"), {"form": "link", "label": "Promo", "url": "https://a.com", "icon": "gift",
                                                  "image": gif_upload()})
        item = LinkItem.objects.get()
        self.assertTrue(item.image.name.endswith(".gif"))
        with Image.open(item.image.path) as im:
            self.assertEqual(im.format, "GIF")
            self.assertEqual(im.n_frames, 6)
            self.assertLessEqual(max(im.size), 900)
        self.assertContains(self.client.get("/l/anaclara/"), reverse("links:item_image", args=["anaclara", item.pk]))
        data = {"form": "perfil", "title": "Ana", "bio": "", "instagram": "", "theme": "noite", "button_style": "pilula",
                "accent_color": "#7C3AED", "slug": "anaclara", "avatar": gif_upload("foto.gif", 3, (600, 600))}
        self.client.post(reverse("links:panel"), data)
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.avatar.name.endswith(".gif"))
        with Image.open(self.profile.avatar.path) as im:
            self.assertEqual(im.n_frames, 3)

    def test_selo_verificado_so_no_premium(self):
        self.assertNotContains(self.client.get("/l/anaclara/"), "Perfil verificado")
        self.profile.plan, self.profile.premium_until = LinkProfile.PLAN_PREMIUM, timezone.now() + timedelta(days=30)
        self.profile.save()
        self.assertContains(self.client.get("/l/anaclara/"), "Perfil verificado")
        self.profile.premium_until = timezone.now() - timedelta(days=1)
        self.profile.save()
        self.assertNotContains(self.client.get("/l/anaclara/"), "Perfil verificado")


class GifSizeTests(TestCase):
    def test_gif_no_tamanho_certo_e_guardado_sem_mexer(self):
        from apps.links.forms import clean_image

        up = gif_upload(size=(800, 400))
        raw = up.read()
        up.seek(0)
        self.assertEqual(clean_image(up, (1200, 1200)).read(), raw)

    def test_gif_grande_reduzido_fica_abaixo_do_limite(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        from apps.links.forms import MAX_IMAGE, clean_image

        frames = []
        for i in range(40):  # banner animado com texto que se move (parecido com anúncios reais)
            im = Image.new("RGB", (1200, 628), (240, 244, 250))
            from PIL import ImageDraw

            d = ImageDraw.Draw(im)
            d.ellipse([800 + i * 3, -200, 1300, 330], fill=(190, 210, 245))
            d.rectangle([60, 200, 60 + i * 15, 260], fill=(29, 78, 216))
            frames.append(im)
        buf = io.BytesIO()
        frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=70, loop=0)
        out = clean_image(SimpleUploadedFile("b.gif", buf.getvalue(), content_type="image/gif"), (900, 900)).read()
        self.assertLessEqual(len(out), MAX_IMAGE)
        res = Image.open(io.BytesIO(out))
        self.assertEqual((res.size, res.n_frames), ((900, 471), 40))

    def test_gif_reduz_quadros_preservando_duracao_variavel(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image, ImageSequence

        from apps.links.forms import MAX_IMAGE, _encode_gif, clean_image

        frames = [Image.new("RGB", (100, 50), (i * 16, 80, 160)) for i in range(13)]
        durations = [40 + 10 * i for i in range(13)]
        buf = io.BytesIO()
        frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=durations, loop=0)

        def encode(frames, durations, loop):
            if len(frames) == 13:
                return b"x" * (MAX_IMAGE + 1)
            return _encode_gif(frames, durations, loop)

        with mock.patch("apps.links.forms._encode_gif", side_effect=encode):
            result = clean_image(SimpleUploadedFile("variavel.gif", buf.getvalue(), content_type="image/gif"), (90, 90))
        with Image.open(result) as im:
            self.assertEqual(im.n_frames, 7)
            self.assertEqual(sum(frame.info.get("duration", 0) for frame in ImageSequence.Iterator(im)), sum(durations))


class PublicLinkMediaTests(TestCase):
    def setUp(self):
        cache.clear()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = override_settings(MEDIA_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)
        signup(self.client)
        self.profile = LinkProfile.objects.get()
        self.profile.avatar.save("foto.gif", gif_upload(size=(100, 100)))
        self.item = LinkItem.objects.create(profile=self.profile, label="Banner", url="https://a.com",
                                            image=gif_upload(size=(100, 50)))
        self.ad = LinkAd.objects.create(name="Anuncio", title="Patrocinado", url="https://b.com",
                                        placement=LinkAd.PLACE_TOP, image=gif_upload(size=(120, 63)))
        self.avatar_url = reverse("links:avatar_image", args=[self.profile.slug])
        self.item_url = reverse("links:item_image", args=[self.profile.slug, self.item.pk])
        self.ad_url = reverse("links:ad_image", args=[self.ad.pk])
        self.client.logout()

    def assert_image(self, url, field):
        with field.open("rb") as f:
            expected = f.read()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/gif")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(b"".join(response.streaming_content), expected)

    def test_visitante_recebe_gif_original_de_anuncio_avatar_e_link(self):
        page = self.client.get("/l/anaclara/?previa=1")
        for url, field in ((self.ad_url, self.ad.image), (self.avatar_url, self.profile.avatar),
                           (self.item_url, self.item.image)):
            self.assertContains(page, f'src="{url}"')
            self.assert_image(url, field)
            self.assertEqual(self.client.get(field.url).status_code, 404)

    def test_anuncio_pausado_fora_do_periodo_ou_desabilitado_nao_entrega_imagem(self):
        self.ad.active = False
        self.ad.save()
        self.assertEqual(self.client.get(self.ad_url).status_code, 404)
        self.ad.active = True
        self.ad.starts_at = timezone.now() + timedelta(days=1)
        self.ad.save()
        self.assertEqual(self.client.get(self.ad_url).status_code, 404)
        self.ad.starts_at = None
        self.ad.ends_at = timezone.now() - timedelta(days=1)
        self.ad.save()
        self.assertEqual(self.client.get(self.ad_url).status_code, 404)
        self.ad.ends_at = None
        self.ad.save()
        cfg = LinksSettings.get()
        cfg.ads_enabled = False
        cfg.save()
        self.assertEqual(self.client.get(self.ad_url).status_code, 404)

    def test_link_inativo_ou_perfil_suspenso_nao_entrega_imagem_publica(self):
        self.item.active = False
        self.item.save()
        self.assertEqual(self.client.get(self.item_url).status_code, 404)
        self.client.force_login(self.profile.user)
        self.assert_image(self.item_url, self.item.image)
        self.client.logout()
        self.item.active = True
        self.item.save()
        self.profile.is_suspended = True
        self.profile.save()
        self.assertEqual(self.client.get(self.item_url).status_code, 404)
        self.assertEqual(self.client.get(self.avatar_url).status_code, 404)

    def test_imagem_inexistente_e_link_de_outro_perfil_retornam_404(self):
        signup(self.client, slug="outramarca", email="outra@exemplo.com")
        self.client.logout()
        wrong_url = reverse("links:item_image", args=["outramarca", self.item.pk])
        self.assertEqual(self.client.get(wrong_url).status_code, 404)
        self.ad.image = "links/anuncios/ausente.gif"
        self.ad.save()
        self.assertEqual(self.client.get(self.ad_url).status_code, 404)

    def test_master_visualiza_imagem_de_anuncio_pausado(self):
        self.ad.active = False
        self.ad.save()
        master = get_user_model().objects.create_user(email="master@a.com", password=PASSWORD, is_master=True)
        self.client.force_login(master)
        self.assert_image(self.ad_url, self.ad.image)
