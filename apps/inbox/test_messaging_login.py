from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from apps.inbox.messaging import _page_context, send_text, sync_conversations


class _Account(SimpleNamespace):
    objects = MagicMock()


_Account.objects.filter.return_value.exclude.return_value.exists.return_value = False


class MessagingLoginRoutingTests(SimpleTestCase):
    def setUp(self):
        self.account = _Account(
            pk=42, provider="FACEBOOK_LOGIN", PROVIDER_FACEBOOK_LOGIN="FACEBOOK_LOGIN",
            external_id="ig-id", app_scoped_id="",
            network="INSTAGRAM", STATUS_CONNECTED="CONECTADA", page_id="page-id", access_token="fake-token",
            graph_host="https://graph.facebook.com", has_scope=lambda *args: True,
            is_usable=True, company=SimpleNamespace(is_operational=True), token_expires_at=None,
        )

    @patch("apps.inbox.messaging.cache")
    @patch("apps.inbox.messaging.GraphClient")
    def test_facebook_login_reads_and_sends_via_page(self, graph, cache):
        cache.get.return_value = None
        graph.for_account.return_value.get.return_value = {"access_token": "fake-page-token"}
        page_client = graph.return_value
        page_client.get.return_value = {"data": []}
        self.assertEqual(sync_conversations(self.account), 0)
        self.assertEqual(page_client.get.call_args.args[0], "page-id/conversations")
        send_text(self.account, "participant-id", "teste")
        self.assertEqual(page_client.post.call_args.args[0], "page-id/messages")
        graph.assert_called_with("fake-page-token", "https://graph.facebook.com")

    @patch("apps.inbox.messaging.cache")
    @patch("apps.inbox.messaging.GraphClient")
    def test_facebook_login_subscribes_page_to_webhooks(self, graph, cache):
        cache.get.return_value = None
        graph.for_account.return_value.get.return_value = {"access_token": "fake-page-token"}
        client, node = _page_context(self.account)
        self.assertEqual(node, "page-id")
        self.assertIs(client, graph.return_value)
        client.post.assert_called_once()
        self.assertEqual(client.post.call_args.args[0], "page-id/subscribed_apps")
        self.assertIn("messages", client.post.call_args.kwargs["subscribed_fields"])

    @patch("apps.inbox.messaging.GraphClient")
    def test_instagram_login_is_unchanged(self, graph):
        self.account.provider = "INSTAGRAM_LOGIN"
        self.account.graph_host = "https://graph.instagram.com"
        client, node = _page_context(self.account)
        self.assertIs(client, graph.for_account.return_value)
        self.assertEqual(node, "ig-id")

    @patch("apps.inbox.messaging.cache")
    @patch("apps.inbox.messaging.GraphClient")
    def test_token_rotation_changes_cache_key(self, graph, cache):
        cache.get.return_value = None
        graph.for_account.return_value.get.return_value = {"access_token": "fake-page-token"}
        _page_context(self.account)
        first_key = cache.get.call_args_list[0].args[0]
        self.account.access_token = "replacement-fake-token"
        cache.get.reset_mock()
        _page_context(self.account)
        second_key = cache.get.call_args_list[0].args[0]
        self.assertNotEqual(first_key, second_key)
