import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from api.ai_layers.models import Agent, LanguageModel
from api.authenticate.models import Token
from api.consumption.models import Currency
from api.messaging.models import Conversation, Message
from api.providers.models import AIProvider


class ComposerContextTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(
            name="Compute Unit", defaults={"one_usd_is": 1000}
        )
        provider = AIProvider.objects.create(name="Composer Provider")
        self.llm = LanguageModel.objects.create(
            provider=provider,
            slug="composer-gpt",
            name="Composer GPT",
            context_window=1_000,
        )
        self.user = User.objects.create_user(
            username="composer-user",
            email="composer@example.com",
            password="x",
        )
        self.token = Token.objects.create(user=self.user)
        self.auth = {"HTTP_AUTHORIZATION": f"Token {self.token.key}"}
        self.agent = Agent.objects.create(
            name="Composer Agent",
            salute="Hi",
            user=self.user,
            llm=self.llm,
            pre_approved_tools=[],
        )
        self.conversation = Conversation.objects.create(
            user=self.user,
            title="Composer chat",
        )
        Message.objects.create(
            conversation=self.conversation,
            type="user",
            text="earlier question",
        )

    def test_counts_history_and_draft_against_the_context_window(self):
        captured = {}

        def fake_count(turn):
            captured["inputs"] = turn.inputs
            captured["instructions"] = turn.instructions
            captured["model"] = turn.model_slug
            return 250

        with patch(
            "api.ai_layers.composer_context.count_turn",
            side_effect=fake_count,
        ):
            response = self.client.post(
                "/v1/ai_layers/composer-context/",
                data=json.dumps(
                    {
                        "conversation_id": str(self.conversation.id),
                        "agent_slugs": [self.agent.slug],
                        "draft_text": "draft line",
                    }
                ),
                content_type="application/json",
                **self.auth,
            )

        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["status"], "ready")
        self.assertEqual(body["input_tokens"], 250)
        self.assertEqual(body["context_window"], 1000)
        self.assertEqual(body["percent"], 25.0)
        self.assertEqual(body["model_slug"], "composer-gpt")
        self.assertEqual(sum(body["segments"].values()), 250)
        joined = "\n".join(item.get("content") or "" for item in captured["inputs"])
        self.assertIn("earlier question", joined)
        self.assertIn("draft line", joined)
        self.assertIn(self.agent.name, captured["instructions"])

    def test_hides_another_users_conversation(self):
        other = User.objects.create_user(
            username="composer-other",
            email="other@example.com",
            password="x",
        )
        private = Conversation.objects.create(user=other, title="Private")
        response = self.client.post(
            "/v1/ai_layers/composer-context/",
            data=json.dumps(
                {
                    "conversation_id": str(private.id),
                    "agent_slugs": [self.agent.slug],
                    "draft_text": "hello",
                }
            ),
            content_type="application/json",
            **self.auth,
        )
        self.assertEqual(response.status_code, 403, response.content)

    def test_counts_the_handoff_tool(self):
        self.agent.pre_approved_tools = ["handoff_to_agent"]
        self.agent.save(update_fields=["pre_approved_tools"])
        captured = {}

        def fake_count(turn):
            captured["tools"] = [tool["name"] for tool in turn.tools]
            return 250

        with patch(
            "api.ai_layers.composer_context.count_turn",
            side_effect=fake_count,
        ):
            response = self.client.post(
                "/v1/ai_layers/composer-context/",
                data=json.dumps(
                    {
                        "conversation_id": str(self.conversation.id),
                        "agent_slugs": [self.agent.slug],
                        "draft_text": "draft line",
                    }
                ),
                content_type="application/json",
                **self.auth,
            )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("handoff_to_agent", captured["tools"])
