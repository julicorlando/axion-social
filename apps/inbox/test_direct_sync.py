from unittest.mock import Mock, patch

from django.test import TestCase

from apps.companies.models import Company
from apps.social_accounts.models import SocialAccount
from apps.inbox.models import Conversation, DirectMessage
from apps.inbox import messaging


class DirectSyncTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(trade_name="Teste Direct", slug="teste-direct")
        self.account = SocialAccount.objects.create(
            company=self.company, username="teste", external_id="ig",
            app_scoped_id="ig-scoped", access_token="fake",
            granted_scopes=["instagram_business_manage_messages"],
        )

    def thread(self, thread_id, contact, msg_id, sender):
        return {"id": thread_id, "participants": {"data": [{"id": "ig-scoped"},
                {"id": contact, "username": contact}]}, "messages": {"data": [{
                    "id": msg_id, "from": {"id": sender}, "message": "teste",
                    "created_time": "2026-01-01T12:00:00+0000"}]}}

    def test_paginated_import_and_deduplication(self):
        client = Mock()
        first = {"data": [self.thread("t1", "p1", "m1", "p1")],
                 "paging": {"next": "ignored", "cursors": {"after": "cursor"}}}
        second = {"data": [self.thread("t2", "p2", "m2", "ig-scoped")]}
        client.get.side_effect = [first, second, first, second]
        with patch.object(messaging, "_page_context", return_value=(client, "ig")):
            self.assertEqual(messaging.sync_conversations(self.account), 2)
            self.assertEqual(messaging.sync_conversations(self.account), 2)
        self.assertEqual(client.get.call_args_list[1].kwargs["after"], "cursor")
        self.assertEqual(DirectMessage.objects.count(), 2)
        self.assertEqual(Conversation.objects.get(participant_id="p1").unread, 1)
        self.assertTrue(DirectMessage.objects.get(message_id="m2").from_me)

    def test_received_and_echo_with_attachment_and_missing_id(self):
        messaging.handle_incoming_message(self.account, "p1", "", "m1",
                                          attachments=[{"file_url": "https://example.com/photo.png"}])
        messaging.handle_incoming_message(self.account, "p1", "", "m1")
        messaging.handle_incoming_message(self.account, "p1", "resposta", "m2", echo=True)
        messaging.handle_incoming_message(self.account, "p1", "sem id", "")
        self.assertEqual(DirectMessage.objects.count(), 2)
        self.assertEqual(Conversation.objects.get().unread, 1)
        self.assertEqual(DirectMessage.objects.get(message_id="m1").attachment_url,
                         "https://example.com/photo.png")
        self.assertTrue(DirectMessage.objects.get(message_id="m2").from_me)

    def test_duplicate_connected_accounts_are_not_imported(self):
        other = Company.objects.create(trade_name="Outra", slug="outra-direct")
        SocialAccount.objects.create(company=other, external_id="ig", username="teste", access_token="fake")
        with patch.object(messaging, "_page_context") as context:
            with self.assertRaises(messaging.MessagingError):
                messaging.sync_conversations(self.account)
            context.assert_not_called()
