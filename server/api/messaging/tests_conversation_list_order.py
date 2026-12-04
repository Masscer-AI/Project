from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.ai_layers.models import Agent, LanguageModel
from api.authenticate.models import Token
from api.consumption.models import Currency
from api.messaging.models import Conversation, Message
from api.providers.models import AIProvider
from api.whatsapp.models import WSContact, WSNumber


def _bootstrap():
    Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
    provider, _ = AIProvider.objects.get_or_create(name="List Order Provider")
    LanguageModel.objects.get_or_create(
        slug="list-order-model",
        defaults={"provider": provider, "name": "List Order Model"},
    )


class ConversationListOrderTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="list-order-user",
            email="list-order@example.com",
            password="pass-123456",
        )
        self.token = Token.objects.create(user=self.user)
        self.auth = {"HTTP_AUTHORIZATION": f"Token {self.token.key}"}
        now = timezone.now()
        self._conversation("Created first, active now", now - timedelta(days=10), now)
        self._conversation(
            "Created last, quiet since",
            now - timedelta(days=1),
            now - timedelta(days=9),
        )
        self._conversation(
            "Created in the middle",
            now - timedelta(days=5),
            now - timedelta(days=5),
        )
        self._conversation("No recorded interaction", now - timedelta(days=3), None)

    def _conversation(self, title, created_at, last_message_at):
        conversation = Conversation.objects.create(user=self.user, title=title)
        Message.objects.create(conversation=conversation, type="user", text="hello")
        Conversation.objects.filter(pk=conversation.pk).update(
            created_at=created_at,
            last_message_at=last_message_at,
        )
        return conversation

    def _titles(self, **params):
        response = self.client.get(
            "/v1/messaging/conversations",
            {"scope": "personal", "status": "all", **params},
            **self.auth,
        )
        self.assertEqual(response.status_code, 200, response.content)
        return [row["title"] for row in response.json()["results"]]

    def test_default_order_stays_newest_created(self):
        self.assertEqual(
            self._titles(),
            [
                "Created last, quiet since",
                "No recorded interaction",
                "Created in the middle",
                "Created first, active now",
            ],
        )

    def test_last_interaction_desc_puts_recent_chats_first(self):
        self.assertEqual(
            self._titles(order_by="last_interaction", order_dir="desc"),
            [
                "Created first, active now",
                "No recorded interaction",
                "Created in the middle",
                "Created last, quiet since",
            ],
        )

    def test_last_interaction_asc_is_the_reverse(self):
        self.assertEqual(
            self._titles(order_by="last_interaction", order_dir="asc"),
            [
                "Created last, quiet since",
                "Created in the middle",
                "No recorded interaction",
                "Created first, active now",
            ],
        )

    def test_created_at_column_sorts_independently(self):
        self.assertEqual(
            self._titles(order_by="created_at", order_dir="asc"),
            [
                "Created first, active now",
                "Created in the middle",
                "No recorded interaction",
                "Created last, quiet since",
            ],
        )
        self.assertEqual(
            self._titles(order_by="created_at", order_dir="desc"),
            [
                "Created last, quiet since",
                "No recorded interaction",
                "Created in the middle",
                "Created first, active now",
            ],
        )

    def test_legacy_sort_by_oldest_still_uses_creation_time(self):
        self.assertEqual(
            self._titles(sort_by="oldest")[0],
            "Created first, active now",
        )

    def test_invalid_order_by_is_rejected(self):
        response = self.client.get(
            "/v1/messaging/conversations",
            {"scope": "personal", "order_by": "updated_at"},
            **self.auth,
        )
        self.assertEqual(response.status_code, 400)


class ConversationCustomerIdentityTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="identity-user",
            email="identity@example.com",
            password="pass-123456",
        )
        self.token = Token.objects.create(user=self.user)
        self.auth = {"HTTP_AUTHORIZATION": f"Token {self.token.key}"}

    def test_detail_marks_unnamed_whatsapp_customer_by_phone(self):
        conversation = Conversation.objects.create(
            user=self.user,
            title="WhatsApp thread",
            whatsapp_user_number="5215550001111",
        )
        Message.objects.create(conversation=conversation, type="user", text="hola")

        response = self.client.get(
            f"/v1/messaging/conversations/{conversation.id}/",
            **self.auth,
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["whatsapp_user_number"], "5215550001111")
        self.assertIsNone(body["contact_display_name"])

    def test_detail_includes_contact_display_name(self):
        agent = Agent.objects.create(name="Identity Agent", salute="hi")
        line = WSNumber.objects.create(
            user=self.user,
            agent=agent,
            number="15550001111",
            platform_id="pid-identity",
        )
        contact = WSContact.objects.create(
            ws_number=line,
            number="5215550002222",
            display_name="Ana Ruiz",
        )
        conversation = Conversation.objects.create(
            user=self.user,
            ws_number=line,
            ws_contact=contact,
            whatsapp_user_number="5215550002222",
        )

        response = self.client.get(
            f"/v1/messaging/conversations/{conversation.id}/",
            **self.auth,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["contact_display_name"], "Ana Ruiz")
