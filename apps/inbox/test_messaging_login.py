from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, override_settings

from apps.inbox.messaging import _page_context, send_text, sync_conversations


class _Account(SimpleNamespace):
    objects = MagicMock()


_Account.objects.filter.return_value.exclude.return_value.exists.return_value = False


class MessagingLoginRoutingTests(SimpleTestCase):
    def setUp(self):
        self.account = _Account(
            pk=42, provider="FACEBOOK_LOGIN", PROVIDER_FACEBOOK_LOGIN="FACEBOOK_LOGIN",
            external_id="ig-id", page_id="page-id", access_token="fake-token",
            graph_host="https://graph.facebook.com", has_scope=lambda *args: True,
            app_scoped_id="", network="INSTAGRAM", STATUS_CONNECTED="CONECTADA", is_usable=True,
            company=SimpleNamespace(is_operational=True), token_expires_at=None,
        )

    @override_settings(FACEBOOK_LOGIN_CONFIG_ID="test-config")
    @patch("apps.inbox.messaging.cache")
    @patch("apps.inbox.messaging._debug_token", return_value={"type": "SYSTEM_USER"})
    @patch("apps.inbox.messaging.GraphClient")
    def test_system_user_uses_instagram_id_for_read_and_send(self, graph, debug, cache):
        cache.get.return_value = None
        client = graph.for_account.return_value
        client.get.return_value = {"data": []}
        self.assertEqual(sync_conversations(self.account), 0)
        self.assertEqual(client.get.call_args.args[0], "ig-id/conversations")
        send_text(self.account, "participant-id", "teste")
        self.assertEqual(client.post.call_args.args[0], "ig-id/messages")
        graph.assert_not_called()
        debug.assert_called_with("fake-token")

    @override_settings(FACEBOOK_LOGIN_CONFIG_ID="test-config")
    @patch("apps.inbox.messaging.cache")
    @patch("apps.inbox.messaging._debug_token", return_value={"type": "USER"})
    @patch("apps.inbox.messaging.GraphClient")
    def test_legacy_user_still_uses_page_access_token(self, graph, debug, cache):
        cache.get.return_value = None
        graph.for_account.return_value.get.return_value = {"access_token": "fake-page-token"}
        client, node = _page_context(self.account)
        self.assertEqual(node, "page-id")
        self.assertIs(client, graph.return_value)
        graph.assert_called_once_with("fake-page-token", "https://graph.facebook.com")

    @override_settings(FACEBOOK_LOGIN_CONFIG_ID="test-config")
    @patch("apps.inbox.messaging._debug_token")
    @patch("apps.inbox.messaging.GraphClient")
    def test_instagram_login_is_unchanged(self, graph, debug):
        self.account.provider = "INSTAGRAM_LOGIN"
        self.account.graph_host = "https://graph.instagram.com"
        client, node = _page_context(self.account)
        self.assertIs(client, graph.for_account.return_value)
        self.assertEqual(node, "ig-id")
        debug.assert_not_called()

    @override_settings(FACEBOOK_LOGIN_CONFIG_ID="test-config")
    @patch("apps.inbox.messaging.cache")
    @patch("apps.inbox.messaging._debug_token", return_value={"type": "SYSTEM_USER"})
    @patch("apps.inbox.messaging.GraphClient")
    def test_token_rotation_changes_cache_key(self, graph, debug, cache):
        cache.get.return_value = None
        _page_context(self.account)
        first_key = cache.get.call_args.args[0]
        self.account.access_token = "replacement-fake-token"
        _page_context(self.account)
        second_key = cache.get.call_args.args[0]
        self.assertNotEqual(first_key, second_key)

    @override_settings(FACEBOOK_LOGIN_CONFIG_ID="test-config")
    @patch("apps.inbox.messaging.cache")
    @patch("apps.inbox.messaging._debug_token", return_value={"type": "SYSTEM_USER"})
    @patch("apps.inbox.messaging.GraphClient")
    def test_system_user_subscribes_instagram_account(self, graph, debug, cache):
        cache.get.return_value = None
        client, node = _page_context(self.account)
        self.assertEqual(node, "ig-id")
        client.post.assert_called_once()
        self.assertEqual(client.post.call_args.args[0], "ig-id/subscribed_apps")
        self.assertIn("messages", client.post.call_args.kwargs["subscribed_fields"])

    @override_settings(FACEBOOK_LOGIN_CONFIG_ID="test-config")
    @patch("apps.inbox.messaging.cache")
    @patch("apps.inbox.messaging._debug_token", return_value={"type": "USER"})
    @patch("apps.inbox.messaging.GraphClient")
    def test_legacy_user_subscribes_page(self, graph, debug, cache):
        cache.get.return_value = None
        graph.for_account.return_value.get.return_value = {"access_token": "fake-page-token"}
        _page_context(self.account)
        self.assertEqual(graph.return_value.post.call_args.args[0], "page-id/subscribed_apps")
