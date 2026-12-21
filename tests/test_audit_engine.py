from datetime import timedelta

from django.test import SimpleTestCase
from django.utils import timezone

from apps.growth.audit import compute, diagnose


def post(days, likes, comments=2, kind="IMAGE", product="FEED", caption="Texto", hours=0):
    ts = timezone.now() - timedelta(days=days, hours=hours)
    return {"id": str(days) + kind, "timestamp": ts.strftime("%Y-%m-%dT%H:%M:%S+0000"), "like_count": likes,
            "comments_count": comments, "media_type": kind, "media_product_type": product, "caption": caption}


def profile(media, followers=1000, bio="Salão em Carpina-PE 📍 Agende pelo link 👇", website="https://x.com"):
    return {"username": "teste", "followers_count": followers, "follows_count": 300, "media_count": len(media),
            "biography": bio, "website": website, "media": {"data": media}}


class MotorAnaliseTests(SimpleTestCase):
    def test_post_recente_e_curtidas_ocultas_ficam_fora_da_media(self):
        media = [post(0, 1, hours=2)] + [post(d, 50) for d in range(3, 30, 3)]
        media.append({**post(40, 0), "like_count": None})
        m = compute(profile(media))
        self.assertEqual(m["avg_likes"], 50)
        self.assertEqual(m["hidden_likes"], 1)
        self.assertEqual(m["engagement_sample"], 9)

    def test_reels_tendencia_e_formato_campeao(self):
        media = ([post(d, 200, kind="VIDEO", product="REELS", caption="Agende já! Qual você prefere?")
                  for d in (2, 6, 10)] + [post(d, 20, caption="Agende já") for d in (14, 18, 22)]
                 + [post(d, 20) for d in (40, 50, 60, 70)])
        m = compute(profile(media))
        self.assertEqual(m["formats"]["Vídeo/Reels"], 3)
        self.assertEqual(m["best_format"], "Vídeo/Reels")
        self.assertGreater(m["best_format_lift_pct"], 25)
        self.assertGreater(m["engagement_trend_pct"], 100)
        self.assertEqual(m["captions_with_question_pct"], 30)
        findings, score = diagnose(m)
        titles = [f["title"] for f in findings]
        self.assertIn("Engajamento crescendo", titles)
        self.assertIn("Vídeo/Reels é o formato campeão", titles)
        self.assertEqual(sum(a["score"] for a in m["score_areas"]), score)
        self.assertEqual([a["area"] for a in m["score_areas"]][0], "Constância")

    def test_perfil_parado_sem_link_tem_nota_baixa(self):
        media = [post(d, 3, comments=0) for d in range(60, 90, 5)]
        m = compute(profile(media, bio="oi", website=""))
        findings, score = diagnose(m)
        self.assertLess(score, 45)
        self.assertEqual(findings[0]["severity"], "alta")
        self.assertIn("Sem link na bio", [f["title"] for f in findings])

    def test_cta_por_palavra_inteira(self):
        m = compute(profile([post(d, 10, caption="jovem talento, administração") for d in (3, 6, 9)]))
        self.assertEqual(m["captions_with_cta_pct"], 0)
