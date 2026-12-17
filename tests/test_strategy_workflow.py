from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.analytics.models import MediaInsight
from apps.growth.models import MonthlyGoal, ProfileAudit, ProfileOpportunity
from apps.growth.strategy import comparison, performance
from apps.inbox.models import Conversation, DirectMessage
from apps.inbox.workflow import response_stats
from apps.instagram.models import WebhookEvent

from .factories import PASSWORD, make_account, make_company, make_user


class StrategyWorkflowTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.account = make_account(self.company)
        self.user = make_user("estrategia@example.com", self.company)
        self.client.login(email=self.user.email, password=PASSWORD)

    def test_goals_are_company_scoped(self):
        response = self.client.post(reverse("growth:save_goal"), {"account": self.account.pk,
                                                                  "followers": 200, "posts": 12})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(MonthlyGoal.objects.get().followers_target, 200)
        other = make_account(make_company("outra"), external_id="99")
        self.assertEqual(self.client.post(reverse("growth:save_goal"), {
            "account": other.pk, "followers": 100, "posts": 4}).status_code, 404)

    def test_profile_comparison_and_pdf(self):
        previous = ProfileAudit.objects.create(company=self.company, username="perfil", status="PRONTO",
                                               metrics={"followers": 100}, score=70)
        current = ProfileAudit.objects.create(company=self.company, username="perfil", status="PRONTO",
                                              metrics={"followers": 120}, score=75)
        self.assertIn(("Seguidores", 100, 120, 20), comparison(current, previous))
        response = self.client.post(reverse("growth:opportunities"), {"audit": current.pk, "stage": "PROPOSTA",
                                                                      "value": "150.00", "proposal": "Plano mensal"})
        self.assertEqual(response.status_code, 302)
        item = ProfileOpportunity.objects.get(audit=current)
        pdf = self.client.get(reverse("growth:proposal_pdf", args=[item.pk]))
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_ranking_does_not_use_other_company_or_null_metrics(self):
        now = timezone.now()
        MediaInsight.objects.create(company=self.company, social_account=self.account, media_id="a",
                                    posted_at=now, likes=10)
        MediaInsight.objects.create(company=self.company, social_account=self.account, media_id="b", posted_at=now)
        other_company = make_company("outra")
        other = make_account(other_company, external_id="99")
        MediaInsight.objects.create(company=other_company, social_account=other, media_id="c",
                                    posted_at=now, likes=999)
        ranking, _, change = performance(self.account, now)
        self.assertEqual([m.media_id for m in ranking], ["a"])
        self.assertIsNone(change)

    def test_workflow_assignment_and_reply_indicator(self):
        conv = Conversation.objects.create(company=self.company, social_account=self.account, participant_id="1")
        other = make_user("outra@example.com", make_company("outra"))
        url = reverse("inbox:workflow_update", args=[conv.pk])
        self.client.post(url, {"stage": "ATENDIMENTO", "assigned": other.pk, "label": "X"})
        conv.refresh_from_db()
        self.assertIsNone(conv.assigned_to)
        self.client.post(url, {"stage": "ATENDIMENTO", "assigned": self.user.pk, "label": "X"})
        conv.refresh_from_db()
        self.assertEqual((conv.stage, conv.assigned_to_id), ("ATENDIMENTO", self.user.pk))
        now = timezone.now()
        DirectMessage.objects.create(conversation=conv, sent_at=now - timedelta(minutes=10))
        DirectMessage.objects.create(conversation=conv, sent_at=now - timedelta(minutes=8),
                                     from_me=True, automated=True)
        DirectMessage.objects.create(conversation=conv, sent_at=now - timedelta(minutes=5), from_me=True)
        self.assertEqual(response_stats(self.company, now), (5, 1))

    def test_mentions_only_own_company(self):
        WebhookEvent.objects.create(company=self.company, social_account=self.account, entry_id="1",
                                    field="mentions", dedup_key="test1", payload={
                                        "entry_id": "1", "change": {"field": "mentions", "value": {"media_id": "m123"}}})
        response = self.client.get(reverse("growth:mentions"))
        self.assertContains(response, "m123")
        other_company = make_company("outra")
        other = make_account(other_company, external_id="99")
        WebhookEvent.objects.create(company=other_company, social_account=other, entry_id="2",
                                    field="mentions", dedup_key="test2", payload={
                                        "entry_id": "2", "change": {"field": "mentions", "value": {"media_id": "secret"}}})
        self.assertNotContains(self.client.get(reverse("growth:mentions")), "secret")

    def test_suggestion_requires_human_send(self):
        conv = Conversation.objects.create(company=self.company, social_account=self.account,
                                            participant_id="1", last_inbound_at=timezone.now())
        with mock.patch("apps.inbox.workflow.ai.run", return_value="Olá, como podemos ajudar?") as ai_call, \
                mock.patch("apps.inbox.messaging.send_text") as send:
            self.client.post(reverse("inbox:suggest_reply", args=[conv.pk]), {"intent": "welcome"})
        ai_call.assert_called_once()
        send.assert_not_called()
        self.assertEqual(conv.messages.count(), 0)
