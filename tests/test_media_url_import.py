import io
from tempfile import TemporaryDirectory
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.media_library.models import MediaAsset
from apps.media_library.services import UploadError, fetch_url

from .factories import make_company, make_user


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (40, 50), "purple").save(buf, "PNG")
    return buf.getvalue()


class MediaUrlImportTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        s = override_settings(MEDIA_ROOT=directory.name)
        s.enable()
        self.addCleanup(s.disable)
        self.company = make_company("links")
        self.admin = make_user("admin@links.test", self.company)

    def test_importa_imagens_por_link(self):
        self.client.force_login(self.admin)
        with mock.patch("apps.media_library.services.fetch_url", return_value=png_bytes()) as fetch:
            r = self.client.post(reverse("media_library:upload"), {
                "urls": "https://exemplo.com/a/post-1.png\n\nhttps://exemplo.com/a/post-2.png", "category": "geral"},
                HTTP_ACCEPT="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(fetch.call_count, 2)
        names = sorted(MediaAsset.objects.filter(company=self.company).values_list("original_name", flat=True))
        self.assertEqual(names, ["post-1.png", "post-2.png"])

    def test_extensao_invalida_nem_baixa(self):
        self.client.force_login(self.admin)
        with mock.patch("apps.media_library.services.fetch_url") as fetch:
            r = self.client.post(reverse("media_library:upload"), {"urls": "https://exemplo.com/script.exe"},
                                 HTTP_ACCEPT="application/json")
        self.assertEqual(r.status_code, 400)
        fetch.assert_not_called()

    def test_recusa_http_e_rede_interna(self):
        with self.assertRaises(UploadError):
            fetch_url("http://exemplo.com/a.png")
        with self.assertRaises(UploadError):
            fetch_url("https://127.0.0.1/a.png")
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("10.0.0.5", 443))]):
            with self.assertRaises(UploadError):
                fetch_url("https://interno.exemplo.com/a.png")
