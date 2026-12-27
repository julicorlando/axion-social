import io
from unittest import mock

import httpx
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from apps.media_library.models import MediaAsset
from apps.media_library.services import UploadError, import_from_url

from .factories import make_company, make_user


def _jpg():
    b = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 50, 80)).save(b, "JPEG")
    return b.getvalue()


def _transport(routes):
    def handler(request):
        status, headers, body = routes[str(request.url)]
        return httpx.Response(status, headers=headers, content=body)
    return httpx.MockTransport(handler)


class ImportUrlTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.user = make_user("dono@e.com", self.company)

    def _run(self, url, routes, public=True):
        transport = _transport(routes)

        def fake_stream(method, u, **kw):
            kw.pop("follow_redirects", None)
            client = httpx.Client(transport=transport)
            return client.stream(method, u, **{k: v for k, v in kw.items() if k in ("headers",)})

        with mock.patch("apps.media_library.services._public_host", return_value=public), \
                mock.patch.object(httpx, "stream", side_effect=fake_stream):
            return import_from_url(self.company, url, self.user)

    def test_importa_imagem_com_redirecionamento(self):
        url = "https://raw.example.com/a/story.jpg"
        asset = self._run("https://ex.com/x", {
            "https://ex.com/x": (302, {"location": url}, b""),
            url: (200, {"content-type": "image/jpeg"}, _jpg())})
        self.assertEqual(asset.kind, MediaAsset.KIND_IMAGE)
        self.assertEqual(asset.original_name, "story.jpg")
        self.assertEqual(asset.width, 40)

    def test_bloqueia_links_invalidos(self):
        for url in ["http://ex.com/a.jpg", "https://user:pw@ex.com/a.jpg", "https://ex.com:8443/a.jpg", "ftp://x"]:
            with self.assertRaises(UploadError):
                self._run(url, {})
        with self.assertRaisesMessage(UploadError, "não pode ser acessado"):
            self._run("https://intranet/a.jpg", {}, public=False)
        with self.assertRaisesMessage(UploadError, "não é de uma imagem"):
            self._run("https://ex.com/p", {"https://ex.com/p": (200, {"content-type": "text/html"}, b"<html>")})

    def test_endereco_interno_real(self):
        from apps.media_library.services import _public_host

        self.assertFalse(_public_host("localhost"))
        self.assertFalse(_public_host("127.0.0.1"))
        self.assertFalse(_public_host("10.0.0.5"))
        self.assertFalse(_public_host("169.254.169.254"))

    def test_tela(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("media_library:list")), "importe por link")
        with mock.patch("apps.media_library.services.import_from_url", side_effect=UploadError("Link ruim")):
            r = self.client.post(reverse("media_library:import_url"), {"url": "https://x"}, follow=True)
        self.assertContains(r, "Link ruim")
