from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from api.ai_layers.models import Agent, AgentKind, LanguageModel
from api.authenticate.models import Organization, Token, UserProfile
from api.consumption.models import Consumption, Currency, OrganizationWallet
from api.messaging.models import Conversation, Message
from api.payments.models import WinningRates
from api.preferences.models import UserPreferences
from api.providers.models import AIProvider

SESSION_URL = "/v1/ai_layers/live/session/"
CONVERSATION_URL = "/v1/ai_layers/live/conversation/"
PREFERENCES_URL = "/v1/preferences/"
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

    def _post(self, url, user, payload=None):
        token = Token.objects.create(user=user)
        return self.client.post(
            url,
            payload or {},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )

    def _session(self, user):
        return self._post(SESSION_URL, user)

    def _conversation(self, user, agent_slug=None):
        return self._post(
            CONVERSATION_URL, user, {"agent_slug": agent_slug or self.agent.slug}
        )

    def _preferences(self, **changes):
        token = Token.objects.create(user=self.owner)
        return self.client.put(
            PREFERENCES_URL,
            changes,
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )

    def _usage(self, **changes):
        return {
            "user_id": self.owner.id,
            "live_model": "gpt-live-1",
            "seconds": 60,
            "delegate_model": "gpt-6-luna",
            "input_tokens": 0,
            "output_tokens": 0,
            **changes,
        }

    @patch(SUBSCRIPTION, return_value=(True, ""))
    def test_owner_gets_the_session_setup_with_their_agents(self, _subscription):
        response = self._session(self.owner)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["user_id"], self.owner.id)
        self.assertEqual(body["live_model"], "gpt-live-1")
        self.assertEqual(body["voice"], "marin")
        self.assertFalse(body["video"])
        self.assertIn(
            {
                "slug": self.agent.slug,
                "name": "Live Agent",
                "description": "Answers questions about invoices.",
            },
            body["agents"],
        )

    @patch(SUBSCRIPTION, return_value=(True, ""))
    def test_session_leaves_out_platform_assistants(self, _subscription):
        self.agent.agent_kind = AgentKind.PLATFORM_ASSISTANT
        self.agent.save()
        slugs = [agent["slug"] for agent in self._session(self.owner).json()["agents"]]
        self.assertNotIn(self.agent.slug, slugs)

    @patch(SUBSCRIPTION, return_value=(True, ""))
    def test_session_without_agents_is_refused(self, _subscription):
        Agent.objects.all().delete()
        response = self._session(self.owner)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "no_agents")

    @patch(SUBSCRIPTION, return_value=(True, ""))
    def test_session_uses_the_persons_live_model_and_voice(self, _subscription):
        response = self._preferences(live_model="gpt-live-1.2", live_voice="vesper")
        self.assertEqual(response.status_code, 200)
        body = self._session(self.owner).json()
        self.assertEqual(body["live_model"], "gpt-live-1.2")
        self.assertEqual(body["voice"], "vesper")
        self.assertTrue(body["video"])

    def test_unknown_live_voice_is_rejected(self):
        self.assertEqual(self._preferences(live_voice="not-a-voice").status_code, 400)
        self.assertFalse(
            UserPreferences.objects.filter(user=self.owner)
            .exclude(live_voice="")
            .exists()
        )

    def test_options_list_the_models_and_voices(self):
        token = Token.objects.create(user=self.owner)
        body = self.client.get(
            "/v1/ai_layers/live/options/", HTTP_AUTHORIZATION=f"Token {token.key}"
        ).json()
        self.assertEqual(body["default_voice"], "marin")
        self.assertIn(
            {"id": "gpt-live-1.2", "name": "GPT-Live 1.2", "video": True},
            body["models"],
        )
        self.assertIn(
            {"id": "vesper", "name": "Vesper", "accent": "british", "gender": "masculine"},
            body["voices"],
        )

    def test_member_without_the_flag_is_refused(self):
        self.assertEqual(self._session(self.member).status_code, 403)
        self.assertEqual(self._conversation(self.member).status_code, 403)

    def test_each_task_conversation_is_new_and_belongs_to_the_person(self):
        first = self._conversation(self.owner)
        second = self._conversation(self.owner)
        self.assertEqual(first.status_code, 201)
        ids = {first.json()["conversation_id"], second.json()["conversation_id"]}
        self.assertEqual(len(ids), 2)
        self.assertEqual(
            Conversation.objects.filter(id__in=ids, user=self.owner).count(), 2
        )

    def test_conversation_for_an_agent_out_of_reach_is_not_found(self):
        before = Conversation.objects.count()
        self.assertEqual(self._conversation(self.owner, "no-such-agent").status_code, 404)
        self.agent.agent_kind = AgentKind.PLATFORM_ASSISTANT
        self.agent.save()
        self.assertEqual(self._conversation(self.owner).status_code, 404)
        self.assertEqual(Conversation.objects.count(), before)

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
    def test_usage_charges_more_for_the_time_video_was_shared(self, _subscription):
        self.client.post(
            USAGE_URL,
            self._usage(live_model="gpt-live-1.2", seconds=120, video_seconds=60),
            content_type="application/json",
            **INTERNAL,
        )
        charge = Consumption.objects.get(is_for="live_voice")
        self.assertEqual(charge.amount, Decimal("138"))

    def test_usage_with_more_video_than_call_time_is_rejected(self):
        response = self.client.post(
            USAGE_URL,
            self._usage(seconds=60, video_seconds=61),
            content_type="application/json",
            **INTERNAL,
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Consumption.objects.exists())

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
