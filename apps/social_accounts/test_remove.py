from types import SimpleNamespace

from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import RequestFactory, TestCase

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.companies.models import Company
from apps.companies.roles import ADMIN, SOCIAL_MEDIA
from apps.inbox.models import Conversation, DirectMessage
from apps.instagram.models import WebhookEvent
from apps.publications.models import Publication, PublicationStatus

from .models import SocialAccount
from .views import remove


class RemoveAccountTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(trade_name="Loja", slug="loja")
        self.account = SocialAccount.objects.create(company=self.company, username="loja", external_id="1")
        self.request = RequestFactory().post("/", {"handle": "@loja"})
        self.request.user = User.objects.create(email="admin@example.org")
        self.request.company = self.company
        self.request.membership = SimpleNamespace(role=ADMIN)
        self.request.session = {}
        self.request._messages = FallbackStorage(self.request)

    def test_removes_only_target(self):
        other = SocialAccount.objects.create(company=self.company, username="outra", external_id="2")
        conversation = Conversation.objects.create(company=self.company, social_account=self.account,
                                                   participant_id="3")
        DirectMessage.objects.create(conversation=conversation, text="Teste")
        WebhookEvent.objects.create(company=self.company, social_account=self.account, payload={}, dedup_key="a")
        Publication.objects.create(company=self.company, social_account=self.account, title="Post",
                                   status=PublicationStatus.AGENDADO)
        self.assertEqual(remove(self.request, self.account.pk).status_code, 302)
        self.assertTrue(AuditLog.objects.filter(company=self.company, action="social.removed").exists())
        self.assertEqual(list(SocialAccount.objects.all()), [other])
        for model in (Conversation, DirectMessage, WebhookEvent, Publication):
            self.assertFalse(model.objects.exists())

    def test_access(self):
        self.request.membership.role = SOCIAL_MEDIA
        with self.assertRaises(PermissionDenied):
            remove(self.request, self.account.pk)
        self.request.membership.role = ADMIN
        self.request.company = Company.objects.create(slug="outra", trade_name="Outra")
        with self.assertRaises(Http404):
            remove(self.request, self.account.pk)
        self.account.refresh_from_db()

    def test_confirmation_and_processing(self):
        self.request.method = "GET"
        self.assertEqual(remove(self.request, self.account.pk).status_code, 200)
        self.request.method = "POST"
        self.request.POST = {"handle": "@outra"}
        self.assertEqual(remove(self.request, self.account.pk).status_code, 400)
        self.request.POST = {"handle": "@loja"}
        Publication.objects.create(company=self.company, social_account=self.account, title="Post",
                                   status=PublicationStatus.PROCESSANDO)
        self.assertEqual(remove(self.request, self.account.pk).status_code, 409)
        self.account.refresh_from_db()
