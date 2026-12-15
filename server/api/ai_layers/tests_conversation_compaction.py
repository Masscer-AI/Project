from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from api.ai_layers.agent_loop import AgentLoopResult
from api.ai_layers.conversation_compaction import (
    ensure_before_turn,
    select_tail,
    write_compaction,
)
from api.ai_layers.models import Agent, LanguageModel
from api.ai_layers.tasks import conversation_agent_task
from api.consumption.models import Currency
from api.messaging.models import Conversation, Message
from api.providers.models import AIProvider


class _Row:
    def __init__(self, kind: str, text: str):
        self.type = kind
        self.text = text


class SelectTailTests(TestCase):
    def test_tail_keeps_a_question_with_its_answer(self):
        rows = [_Row("user", f"m{index}") for index in range(22)]
        rows[1].text = "keep-this-question"
        rows[2].type = "assistant"
        rows[2].text = "its-answer"

        folded, tail = select_tail(rows)

        self.assertEqual([row.text for row in folded], ["m0"])
        self.assertEqual(tail[0].text, "keep-this-question")
        self.assertEqual(tail[1].text, "its-answer")
        self.assertEqual(len(tail), 21)


class CompactionWriteTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(
            name="Compute Unit", defaults={"one_usd_is": 1000}
        )
        provider = AIProvider.objects.create(name="Compaction Write Provider")
        LanguageModel.objects.create(
            provider=provider,
            slug="compaction-write-gpt",
            name="Compaction Write GPT",
            context_window=1_000,
        )
        self.user = User.objects.create_user(
            username="compaction-writer",
            email="compaction-writer@example.com",
            password="x",
        )
        self.conversation = Conversation.objects.create(
            user=self.user,
            title="Compaction",
        )

    def test_second_compaction_replaces_the_note_and_skips_folded_messages(self):
        already = Message.objects.create(
            conversation=self.conversation,
            type="user",
            text="already-folded-secret",
        )
        self.conversation.compaction_note = "OLD NOTE"
        self.conversation.compacted_through_message_id = already.id
        self.conversation.save(
            update_fields=["compaction_note", "compacted_through_message_id"]
        )
        Message.objects.create(
            conversation=self.conversation,
            type="user",
            text="please review the contract",
            attachments=[
                {
                    "type": "file",
                    "name": "contract.pdf",
                    "attachment_id": "att-481",
                }
            ],
        )
        for index in range(24):
            Message.objects.create(
                conversation=self.conversation,
                type="user",
                text=f"aged-{index}",
            )

        captured = {}

        def fake_create(_client, **kwargs):
            captured["input"] = kwargs["input"]
            captured["model"] = kwargs["model"]
            return SimpleNamespace(output_text="NEW NOTE")

        with patch("api.privacy.gate.responses_create", side_effect=fake_create):
            wrote = write_compaction(self.conversation, user_id=self.user.id)

        self.assertTrue(wrote)
        self.assertEqual(captured["model"], "gpt-6-luna")
        self.assertIn("OLD NOTE", captured["input"])
        self.assertIn("please review the contract", captured["input"])
        self.assertIn("att-481", captured["input"])
        self.assertIn("contract.pdf", captured["input"])
        self.assertNotIn("already-folded-secret", captured["input"])
        self.assertNotIn("aged-23", captured["input"])
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.compaction_note, "NEW NOTE")
        self.assertNotEqual(
            self.conversation.compacted_through_message_id,
            already.id,
        )

    def test_twenty_or_fewer_messages_do_not_compact(self):
        for index in range(5):
            Message.objects.create(
                conversation=self.conversation,
                type="user",
                text=f"short-{index}",
            )

        with (
            patch("api.privacy.gate.responses_create") as create,
            patch(
                "api.ai_layers.conversation_compaction.conversation_fill_ratio"
            ) as fill_ratio,
        ):
            outcome = ensure_before_turn(
                self.conversation,
                user=self.user,
                agent_slugs=["unused"],
                notify_route_id=self.user.id,
                client_datetime=None,
                multiagentic_modality="isolated",
                is_cancelled=lambda: False,
            )

        self.assertEqual(outcome, "ready")
        create.assert_not_called()
        fill_ratio.assert_not_called()
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.compaction_note, "")
        self.assertIsNone(self.conversation.compacted_through_message_id)


class CompactionTurnTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(
            name="Compute Unit", defaults={"one_usd_is": 1000}
        )
        provider = AIProvider.objects.create(name="Compaction Provider")
        self.llm = LanguageModel.objects.create(
            provider=provider,
            slug="compaction-gpt",
            name="Compaction GPT",
            context_window=1_000,
        )
        self.user = User.objects.create_user(
            username="compaction-turn",
            email="compaction-turn@example.com",
            password="x",
        )
        self.agent = Agent.objects.create(
            name="Compaction Agent",
            salute="Hi",
            user=self.user,
            llm=self.llm,
            pre_approved_tools=[],
        )
        self.conversation = Conversation.objects.create(
            user=self.user,
            title="Long chat",
        )
        Message.objects.create(
            conversation=self.conversation,
            type="user",
            text="fold-me-early",
        )
        for index in range(20):
            Message.objects.create(
                conversation=self.conversation,
                type="user",
                text=f"kept-{index}",
            )

    @patch("api.ai_layers.conversation_compaction.compact_conversation_task.delay")
    @patch("api.notify.actions.notify_user")
    @patch("api.ai_layers.tools.resolve_tools", return_value=[])
    @patch("api.ai_layers.agent_loop.AgentLoop")
    @patch(
        "api.ai_layers.conversation_compaction.conversation_fill_ratio",
        return_value=0.9,
    )
    @patch("api.privacy.gate.responses_create")
    def test_turn_over_threshold_emits_compacting_and_uses_the_note(
        self,
        responses_create,
        _fill_ratio,
        agent_loop,
        _resolve_tools,
        notify_user,
        _delay,
    ):
        responses_create.return_value = SimpleNamespace(
            output_text="Kept summary of the thread."
        )
        captured = {}

        def run(inputs):
            captured["inputs"] = inputs
            return AgentLoopResult(
                output="ok",
                messages=[],
                iterations=1,
                tool_calls=[],
            )

        agent_loop.create.return_value.run.side_effect = run

        result = conversation_agent_task(
            conversation_id=str(self.conversation.id),
            user_inputs=[{"type": "input_text", "text": "hello"}],
            tool_names=[],
            agent_slugs=[self.agent.slug],
            user_id=self.user.id,
        )

        self.assertEqual(result["status"], "completed", result)
        compacting = [
            call.args[2]
            for call in notify_user.call_args_list
            if call.args[1] == "agent_events_channel"
            and isinstance(call.args[2], dict)
            and call.args[2].get("type") == "compacting"
            and call.args[2].get("waiting") is True
        ]
        self.assertTrue(compacting)
        joined = "\n".join(
            str(item.get("content") or "") for item in captured["inputs"]
        )
        self.assertIn("Earlier in this conversation:", joined)
        self.assertIn("Kept summary of the thread.", joined)
        self.assertNotIn("fold-me-early", joined)
        self.conversation.refresh_from_db()
        self.assertEqual(
            self.conversation.compaction_note,
            "Kept summary of the thread.",
        )
