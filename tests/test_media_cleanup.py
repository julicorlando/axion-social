from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.designer.models import DesignProject
from apps.media_library import cleanup
from apps.media_library.models import MediaAsset
from apps.publications.models import Publication, PublicationEvent, PublicationMedia, PublicationStatus

from .factories import make_company, make_image, make_publication

S = PublicationStatus


@override_settings(MEDIA_AUTO_DELETE_DAYS=10)
class MediaAutoDeleteTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.now = timezone.now()

    def published(self, asset, days_ago):
        return make_publication(self.company, media=[asset], status=S.PUBLICADO,
                                published_at=self.now - timedelta(days=days_ago))

    def test_apaga_midia_publicada_ha_mais_de_10_dias(self):
        old = make_image(self.company)
        pub = self.published(old, 11)
        recent = make_image(self.company)
        self.published(recent, 3)
        self.assertEqual(cleanup.purge_expired_media(now=self.now), 1)
        self.assertFalse(MediaAsset.objects.filter(pk=old.pk).exists())
        self.assertTrue(MediaAsset.objects.filter(pk=recent.pk).exists())
        # a publicação continua no histórico, só sem a mídia
        self.assertTrue(Publication.objects.filter(pk=pub.pk).exists())
        self.assertFalse(PublicationMedia.objects.filter(publication=pub).exists())
        self.assertTrue(PublicationEvent.objects.filter(publication=pub, event="midia_apagada").exists())

    def test_nao_apaga_midia_ainda_em_uso_ou_protegida(self):
        reused = make_image(self.company)
        self.published(reused, 30)
        make_publication(self.company, media=[reused], status=S.AGENDADO)  # vai ser usada de novo
        fav = make_image(self.company)
        fav.is_favorite = True
        fav.save()
        self.published(fav, 30)
        logo = make_image(self.company)
        logo.category = "logotipo"
        logo.save()
        self.published(logo, 30)
        in_template = make_image(self.company)
        self.published(in_template, 30)
        src = f"/midias/{in_template.uuid}/arquivo/original/"
        DesignProject.objects.create(company=self.company, name="T", is_template=True,
                                     canvas_json={"pages": [{"objects": [{"type": "Image", "src": src}]}]})
        never_used = make_image(self.company)
        never_used.created_at = self.now - timedelta(days=60)
        never_used.save()
        self.assertEqual(cleanup.purge_expired_media(now=self.now), 0)
        self.assertEqual(MediaAsset.objects.count(), 5)

    @override_settings(MEDIA_AUTO_DELETE_DAYS=0)
    def test_zero_desliga(self):
        self.published(make_image(self.company), 100)
        self.assertEqual(cleanup.purge_expired_media(now=self.now), 0)
