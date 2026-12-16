import io
import json
import tempfile

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase
from PIL import Image, ImageDraw

from apps.designer import render
from apps.media_library.models import MediaAsset
from apps.publications.models import PublicationStatus as S

from .factories import make_company, make_publication


def fake_art(size, box):
    """Arte no formato antigo: fundo liso, foto com textura e selo branco no canto."""
    im = Image.new("RGB", size, "#23185A")
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = box
    for y in range(y0, y1, 6):
        for x in range(x0, x1, 6):
            d.rectangle((x, y, x + 5, y + 5), fill=((x * 7) % 200 + 30, (y * 5) % 180 + 40, (x + y) % 150 + 60))
    d.rounded_rectangle((x0 + 14, y0 + 18, x0 + 176, y0 + 146), radius=18, fill="white")
    d.rectangle((x0 + 70, y0 + 50, x0 + 120, y0 + 100), fill="#1E2A78")
    d.text((x0, y1 + 80), "Texto antigo da arte", fill="white")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue()


class RenderTests(TestCase):
    def test_detecta_foto_e_selo(self):
        im = Image.open(io.BytesIO(fake_art((1080, 1920), (70, 243, 1011, 797))))
        box = render.detect_photo_box(im)
        self.assertLess(abs(box[0] - 70), 12)
        self.assertLess(abs(box[1] - 243), 12)
        self.assertLess(abs(box[3] - 797), 12)
        photo, logo = render.extract_photo(im)
        self.assertIsNotNone(logo)
        self.assertGreater(photo.width, 800)

    def test_renderiza_story_e_carrossel(self):
        im = Image.open(io.BytesIO(fake_art((1080, 1350), (68, 59, 1009, 511))))
        photo, logo = render.extract_photo(im)
        spec = {"titulo": "Um título bem comprido para testar a quebra de linha", "destaque": "título",
                "texto": "Texto de apoio.", "cta": "Agende pelo link"}
        story = Image.open(io.BytesIO(render.render_story(photo, logo, spec, render.THEMES["barbearia"])))
        self.assertEqual(story.size, (1080, 1920))
        slide = Image.open(io.BytesIO(render.render_feed(photo, logo, spec, render.THEMES["odontologia"], 2, 4)))
        self.assertEqual(slide.size, (1080, 1350))


class PacoteConteudoTests(TestCase):
    def test_aplica_legenda_artes_e_remove_tag_ia(self):
        company = make_company("applanner")
        src = MediaAsset(company=company, original_name="AP-S1.jpg", kind=MediaAsset.KIND_IMAGE, width=1080,
                         height=1920, size_bytes=1000, mime_type="image/jpeg")
        src.file.save("AP-S1.jpg", ContentFile(fake_art((1080, 1920), (70, 243, 1011, 797))), save=False)
        src.save()
        pub = make_publication(company, media=[src], post_type="STORY", is_ai_generated=True,
                               status=S.AGUARDANDO_APROVACAO)
        done = make_publication(company, media=[src], post_type="STORY", status=S.PUBLICADO)
        pacote = {"empresa": "applanner", "publicacoes": [
            {"uuid": str(pub.uuid), "nicho": "barbearia", "legenda": "Nova legenda", "hashtags": "#a",
             "slides": [{"origem": src.pk, "titulo": "Novo título", "texto": "Apoio", "cta": "Responda"}]},
            {"uuid": str(done.uuid), "nicho": "geral", "legenda": "x",
             "slides": [{"origem": src.pk, "titulo": "y"}]},
        ]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(pacote, f)
        call_command("aplicar_pacote_conteudo", arquivo=f.name, stdout=io.StringIO())
        pub.refresh_from_db()
        done.refresh_from_db()
        self.assertEqual((pub.caption, pub.title, pub.is_ai_generated), ("Nova legenda", "Novo título", False))
        new = pub.media_items.get().asset
        self.assertTrue(new.original_name.startswith(f"v2-{pub.pk}-"))
        self.assertEqual((new.width, new.height), (1080, 1920))
        self.assertEqual(done.caption, "Legenda de teste")  # publicada não é alterada
        # idempotente: segunda execução não duplica artes
        call_command("aplicar_pacote_conteudo", arquivo=f.name, stdout=io.StringIO())
        self.assertEqual(pub.media_items.get().asset.pk, new.pk)
