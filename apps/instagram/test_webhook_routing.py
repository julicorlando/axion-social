"""Regressões do isolamento de empresas nos webhooks da Meta."""
import hashlib
import hmac
import json
from unittest.mock import patch

from django.test import RequestFactory, TestCase, override_settings

from apps.companies.models import Company
from apps.social_accounts.models import SocialAccount

from .models import WebhookEvent
from .tasks import process_pending_webhooks
from .views import webhook


@override_settings(FACEBOOK_APP_SECRET="test-webhook-secret", INSTAGRAM_APP_SECRET="")
class WebhookRoutingTests(TestCase):
    def setUp(self):
        self.demo = Company.objects.create(trade_name="Demonstração", slug="demo-webhook")
        self.prod = Company.objects.create(trade_name="Produção", slug="prod-webhook")
        self.inactive = SocialAccount.objects.create(
            company=self.demo, external_id="ig-test", username="teste",
            status=SocialAccount.STATUS_DISCONNECTED, access_token="",
        )
        self.active = SocialAccount.objects.create(
            company=self.prod, external_id="ig-test", username="teste",
            provider=SocialAccount.PROVIDER_FACEBOOK_LOGIN,
            status=SocialAccount.STATUS_CONNECTED, access_token="fake-test-token",
        )
        self.message = {
            "sender": {"id": "tester"}, "recipient": {"id": "ig-test"},
            "timestamp": 1700000000000, "message": {"mid": "m-1", "text": "teste autorizado"},
        }

    def deliver(self, entry, *, valid=True):
        body = json.dumps({"object": "instagram", "entry": [entry]}).encode()
        signature = hmac.new(b"test-webhook-secret", body, hashlib.sha256).hexdigest()
        request = RequestFactory().post("/webhooks/meta/", body, content_type="application/json",
                                        HTTP_X_HUB_SIGNATURE_256="sha256=" + (signature if valid else "wrong"))
        with patch("apps.instagram.tasks.process_pending_webhooks.delay"):
            return webhook(request)

    def test_disconnected_duplicate_routes_only_to_active_company(self):
        self.assertEqual(self.deliver({"id": "ig-test", "messaging": [self.message]}).status_code, 200)
        event = WebhookEvent.objects.get()
        self.assertEqual(event.company, self.prod)
        self.assertEqual(event.social_account, self.active)
        self.assertEqual(event.status, "PENDENTE")

    def test_duplicate_active_companies_fail_closed_and_redact_payload(self):
        self.inactive.status = SocialAccount.STATUS_CONNECTED
        self.inactive.access_token = "another-test-token"
        self.inactive.save()
        self.deliver({"id": "ig-test", "messaging": [self.message]})
        event = WebhookEvent.objects.get()
        self.assertEqual(event.status, "IGNORADO")
        self.assertIsNone(event.company_id)
        self.assertIsNone(event.social_account_id)
        self.assertNotIn("teste autorizado", json.dumps(event.payload))

    def test_unmatched_event_has_no_private_payload(self):
        self.deliver({"id": "unknown", "messaging": [self.message]})
        event = WebhookEvent.objects.get()
        self.assertEqual(event.status, "IGNORADO")
        self.assertNotIn("teste autorizado", json.dumps(event.payload))

    def test_messages_change_shape_is_processed(self):
        self.deliver({"id": "ig-test", "changes": [{"field": "messages", "value": self.message}]})
        with patch("apps.inbox.messaging.handle_incoming_message") as handle:
            process_pending_webhooks.run()
            handle.assert_called_once_with(self.active, "tester", "teste autorizado", "m-1", 1700000000000)
        self.assertEqual(WebhookEvent.objects.get().status, "PROCESSADO")

    def test_disconnected_after_queue_does_not_process_message(self):
        self.deliver({"id": "ig-test", "messaging": [self.message]})
        self.active.mark_disconnected()
        with patch("apps.inbox.messaging.handle_incoming_message") as handle:
            process_pending_webhooks.run()
            handle.assert_not_called()
        self.assertEqual(WebhookEvent.objects.get().status, "IGNORADO")

    def test_invalid_signature_is_rejected(self):
        self.assertEqual(self.deliver({"id": "ig-test", "messaging": [self.message]}, valid=False).status_code, 403)
        self.assertFalse(WebhookEvent.objects.exists())
