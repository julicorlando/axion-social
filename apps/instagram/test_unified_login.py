from unittest.mock import Mock, patch

from django.test import TestCase, override_settings

from apps.instagram import oauth


@override_settings(FACEBOOK_LOGIN_CONFIG_ID="123")
class UnifiedLoginTests(TestCase):
    def test_pagination(self):
        client = Mock()
        client.get.side_effect = [
            {"data": [{"id": "1"}], "paging": {"next": "ignored", "cursors": {"after": "a"}}},
            {"data": [{"id": "2"}, {"id": "1"}]},
        ]
        self.assertEqual(list(oauth._assigned_instagram_profiles(client)), ["1", "2"])
        client.get.assert_called_with("me/assigned_instagram_accounts", fields="id,username", limit=100, after="a")

    def connect(self, replies):
        info = {"type": "SYSTEM_USER", "scopes": ["instagram_basic", "instagram_content_publish"]}
        with patch.object(oauth, "_debug_token", return_value=info), patch.object(
            oauth, "GraphClient"
        ) as graph, patch.object(oauth, "SocialAccount") as account:
            graph.return_value.get.side_effect = replies
            account.objects.update_or_create.return_value = ("linked", True)
            result = oauth.connect_facebook_accounts.__wrapped__(Mock(plan=None), Mock(), {"access_token": "test"})
            self.assertEqual(result, ["linked"])
            return account.objects.update_or_create.call_args.kwargs

    def test_shared_without_page(self):
        values = self.connect([{"data": [{"id": "123", "username": "example"}]}, oauth.MetaAPIError("fields")])
        self.assertEqual(values["external_id"], "123")
        self.assertEqual(values["defaults"]["username"], "example")

    def test_page_fallback(self):
        values = self.connect([oauth.MetaAPIError("unsupported", code=100),
                               {"data": [{"id": "9", "instagram_business_account": {"id": "2"}}]},
                               {"id": "2", "username": "example"}])
        self.assertEqual(values["defaults"]["page_id"], "9")

    def test_empty(self):
        with self.assertRaises(oauth.OAuthError):
            self.connect([{"data": []}, {"data": []}])
