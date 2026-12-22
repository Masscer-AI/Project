from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from api.ai_layers.models import Agent, AgentKind, LanguageModel
from api.authenticate.models import Organization, Token, UserProfile
from api.consumption.models import Consumption, Currency, OrganizationWallet
from api.messaging.models import Conversation, Message
from api.payments.models import WinningRates
from api.providers.models import AIProvider

SESSION_URL = "/v1/ai_layers/live/session/"
USAGE_URL = "/v1/ai_layers/live/usage/"
SUBSCRIPTION = "api.ai_layers.live_views._check_org_subscription"
WALLET_SUBSCRIPTION = "api.consumption.actions._check_org_subscription"
INTERNAL = {"HTTP_AUTHORIZATION": "Bearer internal-token"}


def _bootstrap():
    Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
    WinningRates.objects.get_or_create(name="default")
    provider, _ = AIProvider.objects.get_or_create(name="OpenAI-live")
    return LanguageModel.objects.get_or_create(
        slug="gpt-6-luna",
        defaults={
            "provider": provider,
            "name": "GPT-6 Luna",
            "pricing": {
                "text": {
                    "prompt": "1.00 USD / 1000000",
                    "output": "2.00 USD / 1000000",
                }
            },
        },
    )[0]


@override_settings(INTERNAL_MCP_INTROSPECT_TOKEN="internal-token")
class LiveVoiceTests(TestCase):
    def setUp(self):
        llm = _bootstrap()
        self.owner = User.objects.create_user(username="live-owner", password="x")
        self.member = User.objects.create_user(username="live-member", password="x")
        self.outsider = User.objects.create_user(username="live-out", password="x")
        self.org = Organization.objects.create(name="Live Org", owner=self.owner)
        UserProfile.objects.update_or_create(
            user=self.member, defaults={"organization": self.org}
        )
        self.agent = Agent.objects.create(
            name="Live Agent",
            salute="hi",
            act_as="help",
            description="Answers questions about invoices.",
            user=self.owner,
            llm=llm,
            model_slug=llm.slug,
            model_provider="openai",
        )
        self.conv = Conversation.objects.create(
            user=self.owner, organization=self.org
        )
        Message.objects.create(conversation=self.conv, type="user", text="Hello")
        self.outsider_conv = Conversation.objects.create(user=self.outsider)
        self.wallet, _ = OrganizationWallet.objects.get_or_create(
            organization=self.org,
            defaults={"unit": Currency.objects.get(name="Compute Unit")},
        )
        self.wallet.subscription_balance = Decimal("1000")
        self.wallet.purchased_balance = Decimal("0")
        self.wallet.save()

    def _session(self, user, conversation=None, agent_slug=None):
        token = Token.objects.create(user=user)
        return self.client.post(
            SESSION_URL,
            {
                "conversation_id": str((conversation or self.conv).id),
                "agent_slug": agent_slug or self.agent.slug,
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )

    def _messages(self, user, messages):
        token = Token.objects.create(user=user)
        return self.client.post(
            "/v1/ai_layers/live/messages/",
            {
                "conversation_id": str(self.conv.id),
                "agent_slug": self.agent.slug,
                "messages": messages,
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )

    def test_spoken_turns_become_chat_messages(self):
        response = self._messages(
            self.owner,
            [
                {"role": "user", "text": " How are you? "},
                {"role": "assistant", "text": "Fine."},
            ],
        )
        self.assertEqual(response.status_code, 200)
        person, voice = Message.objects.filter(
            id__in=response.json()["message_ids"]
        ).order_by("id")
        self.assertEqual((person.type, person.text), ("user", "How are you?"))
        self.assertEqual(person.metadata, {"source": "live_voice"})
        self.assertEqual((voice.type, voice.text), ("assistant", "Fine."))
        self.assertEqual(voice.versions[0]["agent_slug"], self.agent.slug)
        self.assertEqual(voice.versions[0]["text"], "Fine.")

    def test_spoken_turns_need_conversation_access(self):
        response = self._messages(self.outsider, [{"role": "user", "text": "Hi"}])
        self.assertIn(response.status_code, (403, 404))
        self.assertEqual(Message.objects.filter(conversation=self.conv).count(), 1)

    def test_spoken_turns_reject_bad_rows(self):
        for rows in ([], [{"role": "system", "text": "x"}], [{"role": "user", "text": " "}]):
            self.assertEqual(self._messages(self.owner, rows).status_code, 400)
        self.assertEqual(Message.objects.filter(conversation=self.conv).count(), 1)

    def _usage(self, **changes):
        return {
            "user_id": self.owner.id,
            "conversation_id": str(self.conv.id),
            "live_model": "gpt-live-1",
            "seconds": 60,
            "delegate_model": "gpt-6-luna",
            "input_tokens": 0,
            "output_tokens": 0,
            **changes,
        }

    @patch(SUBSCRIPTION, return_value=(True, ""))
    def test_owner_gets_the_session_setup(self, _subscription):
        response = self._session(self.owner)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["user_id"], self.owner.id)
        self.assertEqual(body["agent_name"], "Live Agent")
        self.assertIn("help", body["agent_prompt"])
        self.assertNotIn("{{act_as}}", body["agent_prompt"])
        self.assertEqual(body["live_model"], "gpt-live-1")
        self.assertEqual(body["recent_messages"], [{"role": "user", "text": "Hello"}])

    @patch(SUBSCRIPTION, return_value=(True, ""))
    def test_session_uses_the_agents_live_model_and_voice(self, _subscription):
        self.agent.live_model = "gpt-live-1.2"
        self.agent.live_voice = "vesper"
        self.agent.save()
        body = self._session(self.owner).json()
        self.assertEqual(body["live_model"], "gpt-live-1.2")
        self.assertEqual(body["voice"], "vesper")

    @patch(SUBSCRIPTION, return_value=(True, ""))
    def test_session_falls_back_to_the_default_voice(self, _subscription):
        self.assertEqual(self._session(self.owner).json()["voice"], "marin")

    def _update_agent(self, **changes):
        token = Token.objects.create(user=self.owner)
        return self.client.put(
            f"/v1/ai_layers/agents/{self.agent.slug}/",
            {"llm": {"slug": self.agent.llm.slug}, **changes},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )

    def test_owner_can_set_the_agents_live_model_and_voice(self):
        response = self._update_agent(live_model="gpt-live-1.2", live_voice="willow")
        self.assertEqual(response.status_code, 200)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.live_model, "gpt-live-1.2")
        self.assertEqual(self.agent.live_voice, "willow")

    def test_unknown_live_voice_is_rejected(self):
        response = self._update_agent(live_voice="not-a-voice")
        self.assertEqual(response.status_code, 400)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.live_voice, "")

    def test_options_list_the_models_and_voices(self):
        token = Token.objects.create(user=self.owner)
        body = self.client.get(
            "/v1/ai_layers/live/options/", HTTP_AUTHORIZATION=f"Token {token.key}"
        ).json()
        self.assertEqual(body["default_voice"], "marin")
        self.assertIn({"id": "gpt-live-1.2", "name": "GPT-Live 1.2"}, body["models"])
        self.assertIn(
            {"id": "vesper", "name": "Vesper", "accent": "british", "gender": "masculine"},
            body["voices"],
        )

    def test_member_without_the_flag_is_refused(self):
        self.assertEqual(self._session(self.member).status_code, 403)

    def test_another_persons_conversation_is_refused(self):
        response = self._session(self.owner, conversation=self.outsider_conv)
        self.assertEqual(response.status_code, 403)

    def test_unknown_conversation_is_not_found(self):
        token = Token.objects.create(user=self.owner)
        response = self.client.post(
            SESSION_URL,
            {"conversation_id": "not-a-uuid", "agent_slug": self.agent.slug},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(response.status_code, 404)

    def test_platform_assistant_is_not_found(self):
        self.agent.agent_kind = AgentKind.PLATFORM_ASSISTANT
        self.agent.save()
        self.assertEqual(self._session(self.owner).status_code, 404)

    @patch(SUBSCRIPTION, return_value=(False, "out_of_balance"))
    def test_blocked_billing_is_refused_with_its_reason(self, _subscription):
        response = self._session(self.owner)
        self.assertEqual(response.status_code, 402)
        self.assertEqual(response.json()["billing_reason"], "out_of_balance")

    def test_usage_needs_the_internal_token(self):
        response = self.client.post(
            USAGE_URL, self._usage(), content_type="application/json"
        )
        self.assertEqual(response.status_code, 401)
        self.assertFalse(Consumption.objects.filter(is_for="live_voice").exists())

    @patch(WALLET_SUBSCRIPTION, return_value=(True, ""))
    def test_usage_charges_the_organization_per_minute(self, _subscription):
        response = self.client.post(
            USAGE_URL, self._usage(), content_type="application/json", **INTERNAL
        )
        self.assertEqual(response.json(), {"billed": True})
        charge = Consumption.objects.get(is_for="live_voice")
        self.assertEqual(charge.user, self.owner)
        self.assertEqual(charge.amount, Decimal("57.5"))
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.subscription_balance, Decimal("942.5"))

    @patch(WALLET_SUBSCRIPTION, return_value=(True, ""))
    def test_usage_also_charges_the_delegate_model_tokens(self, _subscription):
        self.client.post(
            USAGE_URL,
            self._usage(input_tokens=1_000_000, output_tokens=500_000),
            content_type="application/json",
            **INTERNAL,
        )
        tokens = Consumption.objects.get(is_for="llm_interaction")
        self.assertEqual(tokens.amount, Decimal("2300"))

    def test_usage_with_an_unknown_live_model_is_rejected(self):
        response = self.client.post(
            USAGE_URL,
            self._usage(live_model="gpt-live-9"),
            content_type="application/json",
            **INTERNAL,
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Consumption.objects.exists())
