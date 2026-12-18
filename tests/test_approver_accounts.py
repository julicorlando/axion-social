from django.test import TestCase
from django.urls import reverse

from apps.companies.models import Membership
from apps.publications.models import PublicationStatus as S

from .factories import PASSWORD, make_account, make_company, make_image, make_publication, make_user


class ApproverAccountsTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.salao = make_account(self.company, external_id="1", username="salaomaesefilhascarpina")
        self.app = make_account(self.company, external_id="2", username="applannerbr")
        self.admin = make_user("adm@a.com", self.company)
        self.aprovadora = make_user("wilza@a.com", self.company, role="APROVADOR")
        self.m = Membership.objects.get(user=self.aprovadora)
        self.pub_salao = make_publication(self.company, self.salao, media=[make_image(self.company)],
                                          status=S.AGUARDANDO_APROVACAO, title="Story do salão")
        self.pub_app = make_publication(self.company, self.app, media=[make_image(self.company)],
                                        status=S.AGUARDANDO_APROVACAO, title="Post do ApPlanner")

    def login(self, user):
        self.client.login(email=user.email, password=PASSWORD)

    def test_admin_escolhe_contas_do_aprovador(self):
        self.login(self.admin)
        r = self.client.get(reverse("companies:member_edit", args=[self.m.pk]))
        self.assertContains(r, "@salaomaesefilhascarpina")
        self.client.post(reverse("companies:member_edit", args=[self.m.pk]),
                         {"role": "APROVADOR", "is_active": "on", "approval_accounts": [self.salao.pk]})
        self.assertEqual(list(self.m.approval_accounts.all()), [self.salao])
        self.assertContains(self.client.get(reverse("companies:team")), "aprova: @salaomaesefilhascarpina")

    def test_aprovador_restrito_so_ve_e_aprova_a_conta_dele(self):
        self.m.approval_accounts.set([self.salao])
        self.login(self.aprovadora)
        r = self.client.get(reverse("publications:approvals"))
        self.assertContains(r, "Story do salão")
        self.assertNotContains(r, "Post do ApPlanner")
        # não consegue abrir nem aprovar a publicação da outra conta
        self.assertEqual(self.client.get(reverse("publications:detail", args=[self.pub_app.uuid])).status_code, 404)
        self.client.post(reverse("publications:action", args=[self.pub_app.uuid, "aprovar"]))
        self.client.post(reverse("publications:approvals_bulk"),
                         {"ids": [self.pub_app.uuid, self.pub_salao.uuid], "decision": "APROVADO"})
        self.pub_app.refresh_from_db()
        self.pub_salao.refresh_from_db()
        self.assertEqual(self.pub_app.status, S.AGUARDANDO_APROVACAO)
        self.assertEqual(self.pub_salao.status, S.APROVADO)

    def test_sem_contas_marcadas_aprova_todas(self):
        self.login(self.aprovadora)
        r = self.client.get(reverse("publications:approvals"))
        self.assertContains(r, "Story do salão")
        self.assertContains(r, "Post do ApPlanner")

    def test_admin_nao_e_restringido(self):
        Membership.objects.get(user=self.admin).approval_accounts.set([self.salao])
        self.login(self.admin)
        self.assertContains(self.client.get(reverse("publications:approvals")), "Post do ApPlanner")
