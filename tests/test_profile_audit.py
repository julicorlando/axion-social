from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.growth.audit import compute, diagnose
from apps.growth.models import ProfileAudit

from .factories import make_company, make_user


def _profile(n=24, followers=2000):
    now = timezone.now()
    media = []
    for i in range(n):
        cta = i % 2 == 0
        caption = ("Agende pelo link! " if cta else "Bom dia ") + ("x" * (350 if i % 3 == 0 else 40))
        caption += " ?" if i % 4 == 0 else ""
        media.append({"id": str(i), "caption": caption + " #salao #carpina", "like_count": 60 if cta else 20,
                      "comments_count": 3 if cta else 1, "timestamp": (now - timedelta(days=3 * i + 3)).isoformat(),
                      "media_type": "CAROUSEL_ALBUM" if i % 3 == 0 else "IMAGE", "permalink": f"https://x/{i}"})
    return {"username": "salao", "biography": "Salão em Carpina-PE. Agende pelo link 👇", "website": "https://x",
            "followers_count": followers, "follows_count": 300, "media_count": n, "media": {"data": media}}


class AnalisePerfilTests(TestCase):
    def test_novos_indicadores_e_plano(self):
        m = compute(_profile())
        self.assertGreater(m["cta_effect_pct"], 100)
        self.assertIn("Curta (até 80 caracteres)", m["caption_bands"])
        self.assertEqual(len(m["timeline"]), 24)
        self.assertEqual(m["reference_rate"], 3.0)
        self.assertEqual(m["potential_interactions"], 60)
        findings, score = diagnose(m)
        self.assertEqual(sum(a["score"] for a in m["score_areas"]), score)
        self.assertTrue(m["action_plan"])
        self.assertEqual(m["action_plan"], sorted(m["action_plan"], key=lambda x: -x["points"]))
        self.assertTrue(all("points" in f for f in findings))
        self.assertIn(m["score_label"], ("Excelente", "Bom", "Regular", "Crítico"))
        self.assertTrue(any(f["title"].startswith("Chamada para ação funciona") for f in findings))
        # a soma dos pontos perdidos fecha com a nota
        self.assertEqual(100 - sum(f["points"] for f in findings), score)

    def test_tela_e_pdf(self):
        company = make_company()
        self.client.force_login(make_user("a@e.com", company))
        m = compute(_profile())
        findings, score = diagnose(m)
        audit = ProfileAudit.objects.create(company=company, username="salao", status=ProfileAudit.STATUS_DONE,
                                            profile={"username": "salao"}, metrics=m, findings=findings, score=score,
                                            finished_at=timezone.now())
        r = self.client.get(reverse("growth:audit_detail", args=[audit.pk]))
        self.assertContains(r, "Plano de ação priorizado")
        self.assertContains(r, "Nota por área")
        self.assertContains(r, "Posts com chamada x sem")
        self.assertContains(r, "chTimeline")
        pdf = self.client.get(reverse("growth:audit_detail", args=[audit.pk]) + "?pdf=cliente")
        self.assertEqual(pdf["Content-Type"], "application/pdf")

    def test_analise_antiga_sem_campos_novos_ainda_abre(self):
        company = make_company()
        self.client.force_login(make_user("b@e.com", company))
        audit = ProfileAudit.objects.create(company=company, username="velho", status=ProfileAudit.STATUS_DONE,
                                            profile={}, metrics={"followers": 10, "formats": {}, "per_week": 1},
                                            findings=[{"severity": "alta", "area": "Perfil", "title": "t",
                                                       "detail": "d", "action": "a"}], score=40)
        self.assertEqual(self.client.get(reverse("growth:audit_detail", args=[audit.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("growth:audit_detail", args=[audit.pk]) + "?pdf=completo").status_code, 200)
