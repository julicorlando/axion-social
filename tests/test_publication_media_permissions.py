from tempfile import TemporaryDirectory

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.media_library.models import MediaAsset
from apps.publications.models import PublicationStatus

from .factories import make_company, make_image, make_publication, make_user


class PublicationMediaPermissionTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = override_settings(MEDIA_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.company = make_company("midias")
        self.other = make_company("outra")
        self.approver = make_user("aprovador@midias.test", self.company, role="APROVADOR")
        self.customer = make_user("cliente@midias.test", self.company, role="CLIENTE")
        self.admin = make_user("admin@midias.test", self.company)
        self.asset = make_image(self.company)
        self.asset.thumbnail.save("miniatura.jpg", ContentFile(b"miniatura"))
        self.asset.publish_file.save("publicacao.jpg", ContentFile(b"publicacao"))
        self.publication = make_publication(
            self.company, media=[self.asset], status=PublicationStatus.AGUARDANDO_APROVACAO,
        )
        self.draft_asset = make_image(self.company)
        self.draft = make_publication(self.company, media=[self.draft_asset])
        self.unlinked = make_image(self.company)
        self.other_asset = make_image(self.other)
        make_publication(self.other, media=[self.other_asset], status=PublicationStatus.AGUARDANDO_APROVACAO)

    def media_url(self, asset, variant="thumb"):
        return reverse("media_library:file", args=[asset.uuid, variant])

    def assert_media(self, asset, variant, expected):
        response = self.client.get(self.media_url(asset, variant))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertIn("private", response["Cache-Control"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(b"".join(response.streaming_content), expected)
        response.close()

    def test_aprovador_visualiza_todas_as_variantes_da_publicacao(self):
        self.client.force_login(self.approver)
        self.assertEqual(self.client.get(reverse("publications:detail", args=[self.publication.uuid])).status_code, 200)
        self.assert_media(self.asset, "thumb", b"miniatura")
        self.assert_media(self.asset, "publish", b"publicacao")
        self.assert_media(self.asset, "original", b"fake")
        self.assert_media(self.draft_asset, "thumb", b"fake")

    def test_cliente_visualiza_publicacao_mas_nao_rascunho(self):
        self.client.force_login(self.customer)
        self.assert_media(self.asset, "thumb", b"miniatura")
        self.assert_media(self.asset, "publish", b"publicacao")
        self.assertEqual(self.client.get(self.media_url(self.draft_asset)).status_code, 404)

    def test_biblioteca_privada_e_isolamento_entre_empresas(self):
        for user in (self.approver, self.customer):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(self.client.get(reverse("media_library:list")).status_code, 403)
                self.assertEqual(self.client.get(self.media_url(self.unlinked)).status_code, 404)
                self.assertEqual(self.client.get(self.media_url(self.other_asset)).status_code, 404)
                self.client.logout()

    def test_administrador_mantem_acesso_a_biblioteca(self):
        self.client.force_login(self.admin)
        self.assert_media(self.unlinked, "original", b"fake")
        self.assertEqual(self.client.get(self.media_url(self.other_asset)).status_code, 404)

    def test_sem_login_redireciona_e_variante_invalida_nao_entrega_arquivo(self):
        self.assertEqual(self.client.get(self.media_url(self.asset)).status_code, 302)
        self.client.force_login(self.approver)
        self.assertEqual(self.client.get(self.media_url(self.asset, "invalida")).status_code, 404)

    def test_capa_de_reels_vinculada_a_publicacao_visivel(self):
        cover = make_image(self.company)
        video = MediaAsset.objects.create(
            company=self.company, original_name="video.mp4", kind=MediaAsset.KIND_VIDEO,
            width=1080, height=1920, mime_type="video/mp4", size_bytes=10,
        )
        video.file.save("video.mp4", ContentFile(b"video"))
        make_publication(
            self.company, post_type="REELS", media=[video], cover_asset=cover,
            status=PublicationStatus.AGUARDANDO_APROVACAO,
        )
        self.client.force_login(self.approver)
        self.assert_media(cover, "thumb", b"fake")
        response = self.client.get(self.media_url(video, "original"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "video/mp4")
        self.assertEqual(b"".join(response.streaming_content), b"video")
        response.close()
