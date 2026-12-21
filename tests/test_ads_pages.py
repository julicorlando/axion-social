from django.test import TestCase
from django.urls import reverse

from apps.ads.models import AdAccount, AdsConnection

from .factories import make_account, make_company, make_user


class PaginasTrafegoTests(TestCase):
    def test_paginas_renderizam_com_e_sem_conexao(self):
        c = make_company()
        self.client.force_login(make_user("x@e.com", c))
        pages = ("ads:accounts", "ads:boost_pick", "ads:dashboard")
        for n in pages:
            self.assertEqual(self.client.get(reverse(n)).status_code, 200, n)
        self.assertContains(self.client.get(reverse("dashboard:home")), "Tráfego pago")
        AdsConnection.objects.create(company=c, access_token="T", granted_scopes=["ads_read"], fb_user_name="J")
        acc = AdAccount.objects.create(company=c, act_id="act_1", name="Conta", is_active=True,
                                       social_account=make_account(c))
        for n in pages:
            self.assertEqual(self.client.get(reverse(n)).status_code, 200, n)
        self.assertContains(self.client.get(reverse("ads:accounts")), "Só leitura")
        self.assertEqual(self.client.get(reverse("ads:account_edit", args=[acc.pk])).status_code, 200)
