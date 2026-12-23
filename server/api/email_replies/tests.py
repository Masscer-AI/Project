import base64
import hashlib
import hmac
import json
import time
from unittest.mock import MagicMock, Mock, patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from api.ai_layers.models import Agent, LanguageModel
from api.authenticate.models import Organization, UserProfile
from api.consumption.models import Currency
from api.messaging.models import Conversation, Message, MessageAttachment
from api.providers.models import AIProvider

from .inbound import prepare_inbound_reply, strip_quoted_reply
from .models import EmailThread, EmailThreadConversation
from .signature import verify_resend_webhook_signature
from .tasks import process_inbound_email_reply
from .threads import create_email_thread, find_thread_for_addresses

WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"super-secret-signing-key").decode("ascii")


def _bootstrap():
    Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
    provider, _ = AIProvider.objects.get_or_create(name="OpenAI-email-replies")
    LanguageModel.objects.get_or_create(
        slug="gpt-email-replies",
        defaults={"provider": provider, "name": "GPT Email Replies"},
    )


def _sign(body: bytes, message_id: str = "msg_1", timestamp: int | None = None) -> dict:
    ts = str(int(time.time()) if timestamp is None else timestamp)
    key = base64.b64decode(WEBHOOK_SECRET.removeprefix("whsec_"))
    digest = hmac.new(key, f"{message_id}.{ts}.".encode() + body, hashlib.sha256).digest()
    return {
        "HTTP_SVIX_ID": message_id,
        "HTTP_SVIX_TIMESTAMP": ts,
        "HTTP_SVIX_SIGNATURE": "v1," + base64.b64encode(digest).decode("ascii"),
    }


def _received_email(thread, sender="member@example.com", **overrides) -> dict:
    data = {
        "id": "email-1",
        "from": sender,
        "to": [f"holly+{thread.token}@mail.masscer.ai"],
        "cc": [],
        "received_for": [],
        "subject": f"Re: {thread.subject}",
        "text": (
            "Yes, please send me the Q4 numbers.\n\n"
            "On Mon, Dec 21, 2026 at 10:00 AM Holly <holly@mail.masscer.ai> wrote:\n"
            "> Here is the weekly report.\n"
        ),
        "html": None,
        "headers": {"from": f"Member One <{sender}>", "references": "<orig@mail.masscer.ai>"},
        "message_id": "<reply-1@example.com>",
        "authentication": {"spf": "pass", "dkim": "pass", "dmarc": "pass"},
        "attachments": [],
    }
    data.update(overrides)
    return data


class SignatureTests(SimpleTestCase):
    def _verify(self, body: bytes, headers: dict, **kwargs) -> bool:
        return verify_resend_webhook_signature(
            raw_body=body,
            message_id=headers["HTTP_SVIX_ID"],
            timestamp=headers["HTTP_SVIX_TIMESTAMP"],
            signature_header=headers["HTTP_SVIX_SIGNATURE"],
            secret=WEBHOOK_SECRET,
            **kwargs,
        )

    def test_accepts_valid_signature(self):
        body = b'{"type":"email.received"}'
        self.assertTrue(self._verify(body, _sign(body)))

    def test_rejects_tampered_body(self):
        headers = _sign(b'{"type":"email.received"}')
        self.assertFalse(self._verify(b'{"type":"email.sent"}', headers))

    def test_rejects_old_timestamp(self):
        body = b"{}"
        headers = _sign(body, timestamp=int(time.time()) - 600)
        self.assertFalse(self._verify(body, headers))

    def test_accepts_any_matching_signature_in_header(self):
        body = b"{}"
        headers = _sign(body)
        headers["HTTP_SVIX_SIGNATURE"] = "v1,bogus " + headers["HTTP_SVIX_SIGNATURE"]
        self.assertTrue(self._verify(body, headers))

    def test_rejects_without_secret(self):
        body = b"{}"
        headers = _sign(body)
        self.assertFalse(
            verify_resend_webhook_signature(
                raw_body=body,
                message_id=headers["HTTP_SVIX_ID"],
                timestamp=headers["HTTP_SVIX_TIMESTAMP"],
                signature_header=headers["HTTP_SVIX_SIGNATURE"],
                secret="",
            )
        )


class StripQuotedReplyTests(SimpleTestCase):
    def test_removes_gmail_quote(self):
        text = (
            "Sounds good.\n\nOn Mon, Dec 21, 2026 at 10:00 AM Holly\n"
            "<holly@mail.masscer.ai> wrote:\n> old text\n"
        )
        self.assertEqual(strip_quoted_reply(text), "Sounds good.")

    def test_removes_spanish_quote(self):
        text = "Perfecto, gracias.\n\nEl lun, 21 dic 2026 a las 10:00, Holly escribió:\n> hola"
        self.assertEqual(strip_quoted_reply(text), "Perfecto, gracias.")

    def test_removes_outlook_header(self):
        text = "Approved.\n\nFrom: Holly <holly@mail.masscer.ai>\nSent: Monday\nSubject: Report"
        self.assertEqual(strip_quoted_reply(text), "Approved.")

    def test_keeps_plain_reply(self):
        self.assertEqual(strip_quoted_reply("Just this line."), "Just this line.")


@override_settings(
    RESEND_FROM_DOMAIN="mail.masscer.ai",
    RESEND_WEBHOOK_SECRET=WEBHOOK_SECRET,
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class EmailRepliesFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        _bootstrap()
        self.owner = User.objects.create_user(
            username="er-owner", email="owner@example.com", password="x"
        )
        self.member = User.objects.create_user(
            username="er-member", email="member@example.com", password="x"
        )
        self.outsider = User.objects.create_user(
            username="er-outsider", email="outsider@example.com", password="x"
        )
        self.org = Organization.objects.create(name="Email Org", owner=self.owner)
        profile, _ = UserProfile.objects.get_or_create(user=self.member)
        profile.organization = self.org
        profile.is_active = True
        profile.save()
        self.agent = Agent.objects.create(
            name="Holly", slug="holly", salute="Hi", organization=self.org
        )
        self.source = Conversation.objects.create(user=self.owner, organization=self.org)
        self.thread = create_email_thread(
            organization=self.org,
            agent=self.agent,
            created_by_id=self.owner.id,
            source_conversation_id=str(self.source.id),
            subject="Weekly report",
            html="<p>Here is the <b>weekly</b> report.</p>",
            recipient_user_ids=[self.member.id],
        )

    def _service(self, received: dict) -> Mock:
        service = Mock()
        service.get_received_email.return_value = received
        service.list_received_email_attachments.return_value = []
        return service

    def test_thread_is_found_from_plus_address(self):
        found = find_thread_for_addresses([f"Holly+{self.thread.token}@MAIL.masscer.ai"])
        self.assertEqual(found, self.thread)
        self.assertIsNone(find_thread_for_addresses([f"holly+{self.thread.token}@evil.com"]))
        self.assertEqual(self.thread.body_text, "Here is the\nweekly\nreport.")

    def test_reply_from_recipient_opens_conversation_with_context(self):
        prepared = prepare_inbound_reply("email-1", self._service(_received_email(self.thread)))

        self.assertIsNotNone(prepared)
        conversation = prepared.link.conversation
        self.assertEqual(conversation.user, self.member)
        self.assertEqual(conversation.organization, self.org)
        self.assertEqual(conversation.title, "Weekly report")
        seeded = Message.objects.get(conversation=conversation)
        self.assertEqual(seeded.type, "assistant")
        self.assertIn("weekly", seeded.text)
        self.assertEqual(
            prepared.user_inputs,
            [{"type": "input_text", "text": "Yes, please send me the Q4 numbers."}],
        )
        self.assertEqual(prepared.link.last_inbound_message_id, "<reply-1@example.com>")
        self.assertEqual(
            prepared.link.references, "<orig@mail.masscer.ai> <reply-1@example.com>"
        )

    def test_second_reply_reuses_conversation(self):
        first = prepare_inbound_reply("email-1", self._service(_received_email(self.thread)))
        second = prepare_inbound_reply(
            "email-2", self._service(_received_email(self.thread, id="email-2"))
        )
        self.assertEqual(first.link.conversation_id, second.link.conversation_id)
        self.assertEqual(EmailThreadConversation.objects.count(), 1)

    def test_reply_from_non_recipient_is_ignored(self):
        received = _received_email(self.thread, sender="outsider@example.com")
        self.assertIsNone(prepare_inbound_reply("email-1", self._service(received)))
        self.assertFalse(EmailThreadConversation.objects.exists())

    def test_recipient_who_left_organization_is_ignored(self):
        UserProfile.objects.filter(user=self.member).update(is_active=False)
        self.assertIsNone(
            prepare_inbound_reply("email-1", self._service(_received_email(self.thread)))
        )

    def test_unauthenticated_sender_is_ignored(self):
        received = _received_email(
            self.thread, authentication={"spf": "fail", "dkim": "fail", "dmarc": "fail"}
        )
        self.assertIsNone(prepare_inbound_reply("email-1", self._service(received)))

    def test_unknown_token_is_ignored(self):
        received = _received_email(self.thread, to=["holly+" + "0" * 24 + "@mail.masscer.ai"])
        self.assertIsNone(prepare_inbound_reply("email-1", self._service(received)))

    def test_already_processed_email_is_skipped(self):
        conversation = Conversation.objects.create(user=self.member, organization=self.org)
        Message.objects.create(
            conversation=conversation,
            type="user",
            text="hi",
            metadata={"email_inbound_id": "email-1"},
        )
        service = self._service(_received_email(self.thread))
        self.assertIsNone(prepare_inbound_reply("email-1", service))
        service.get_received_email.assert_not_called()

    def _prepare_with_attachments(self, items: list[dict], downloads: dict[str, bytes]):
        received = _received_email(
            self.thread,
            attachments=[
                {k: v for k, v in item.items() if k not in ("size", "download_url")}
                for item in items
            ],
        )
        service = self._service(received)
        service.list_received_email_attachments.return_value = items

        def fake_get(url, timeout):
            response = Mock(content=downloads[url])
            response.raise_for_status.return_value = None
            return response

        with patch("api.email_replies.inbound.requests.get", side_effect=fake_get) as get:
            prepared = prepare_inbound_reply("email-1", service)
        stored = MessageAttachment.objects.filter(
            id__in=[i["attachment_id"] for i in prepared.user_inputs if i["type"] == "input_attachment"]
        )
        return prepared, get, stored

    def test_regular_attachment_and_large_inline_image_are_stored(self):
        photo = b"x" * (20 * 1024)
        items = [
            {
                "id": "a1",
                "filename": "q4.pdf",
                "size": 5,
                "content_type": "application/pdf",
                "content_disposition": "attachment",
                "download_url": "https://cdn.resend.app/a1",
            },
            {
                "id": "a2",
                "filename": "",
                "size": len(photo),
                "content_type": "image/png; name=image.png",
                "content_disposition": "inline",
                "content_id": "img001",
                "download_url": "https://cdn.resend.app/a2",
            },
        ]
        prepared, get, stored = self._prepare_with_attachments(
            items,
            {"https://cdn.resend.app/a1": b"%PDF-", "https://cdn.resend.app/a2": photo},
        )

        self.assertEqual(get.call_count, 2)
        self.assertEqual(
            {(a.metadata["name"], a.content_type) for a in stored},
            {("q4.pdf", "application/pdf"), ("inline-image.png", "image/png")},
        )

    def test_small_inline_images_and_inline_non_images_are_skipped(self):
        items = [
            {
                "id": "logo",
                "filename": "logo.png",
                "size": 4 * 1024,
                "content_type": "image/png",
                "content_disposition": "inline",
                "download_url": "https://cdn.resend.app/logo",
            },
            {
                "id": "nosize",
                "filename": "pixel.gif",
                "size": 0,
                "content_type": "image/gif",
                "content_disposition": "inline",
                "download_url": "https://cdn.resend.app/nosize",
            },
            {
                "id": "inline-doc",
                "filename": "calendar.ics",
                "size": 50 * 1024,
                "content_type": "text/calendar",
                "content_disposition": "inline",
                "download_url": "https://cdn.resend.app/inline-doc",
            },
        ]
        prepared, get, stored = self._prepare_with_attachments(
            items, {"https://cdn.resend.app/nosize": b"GIF89a"}
        )

        get.assert_called_once_with("https://cdn.resend.app/nosize", timeout=60)
        self.assertFalse(stored.exists())
        self.assertEqual(
            prepared.user_inputs,
            [{"type": "input_text", "text": "Yes, please send me the Q4 numbers."}],
        )

    def test_webhook_rejects_bad_signature(self):
        body = json.dumps({"type": "email.received", "data": {"email_id": "email-1"}}).encode()
        headers = _sign(body)
        headers["HTTP_SVIX_SIGNATURE"] = "v1,bogus"
        with patch("api.email_replies.views.process_inbound_email_reply") as task:
            response = self.client.post(
                "/v1/email-replies/resend/webhook/",
                data=body,
                content_type="application/json",
                **headers,
            )
        self.assertEqual(response.status_code, 401)
        task.delay.assert_not_called()

    def test_webhook_enqueues_received_email(self):
        body = json.dumps({"type": "email.received", "data": {"email_id": "email-1"}}).encode()
        with patch("api.email_replies.views.process_inbound_email_reply") as task:
            response = self.client.post(
                "/v1/email-replies/resend/webhook/",
                data=body,
                content_type="application/json",
                **_sign(body),
            )
        self.assertEqual(response.status_code, 200)
        task.delay.assert_called_once_with("email-1")

    def test_webhook_ignores_other_events(self):
        body = json.dumps({"type": "email.delivered", "data": {"email_id": "x"}}).encode()
        with patch("api.email_replies.views.process_inbound_email_reply") as task:
            response = self.client.post(
                "/v1/email-replies/resend/webhook/",
                data=body,
                content_type="application/json",
                **_sign(body),
            )
        self.assertEqual(response.status_code, 200)
        task.delay.assert_not_called()

    def test_task_runs_agent_and_emails_the_answer(self):
        service = self._service(_received_email(self.thread))
        service.send_email.return_value = {"id": "sent-1"}

        def fake_agent_task(**kwargs):
            conversation = Conversation.objects.get(id=kwargs["conversation_id"])
            Message.objects.create(
                conversation=conversation,
                type="user",
                text=kwargs["user_inputs"][0]["text"],
                metadata=kwargs["user_message_metadata"],
            )
            assistant = Message.objects.create(
                conversation=conversation, type="assistant", text="Here are the **Q4** numbers."
            )
            return {"status": "completed", "message_id": assistant.id}

        with (
            patch("api.email_replies.tasks.EmailService", return_value=service),
            patch(
                "api.ai_layers.tasks.conversation_agent_task", side_effect=fake_agent_task
            ) as agent_task,
        ):
            result = process_inbound_email_reply("email-1")

        self.assertEqual(result["status"], "sent")
        run = agent_task.call_args.kwargs
        self.assertEqual(run["agent_slugs"], ["holly"])
        self.assertEqual(run["user_id"], self.member.id)
        self.assertEqual(run["tool_names"], [])
        self.assertEqual(run["user_message_metadata"]["source"], "email_reply")

        sent = service.send_email.call_args.kwargs
        self.assertEqual(sent["to"], ["member@example.com"])
        self.assertEqual(sent["subject"], "Re: Weekly report")
        self.assertEqual(sent["from_email"], "holly@mail.masscer.ai")
        self.assertEqual(sent["from_name"], "Holly")
        self.assertEqual(sent["reply_to"], f"holly+{self.thread.token}@mail.masscer.ai")
        self.assertEqual(sent["headers"]["In-Reply-To"], "<reply-1@example.com>")
        self.assertIn("<strong>Q4</strong>", sent["html"])

        with patch("api.email_replies.tasks.EmailService", return_value=service):
            again = process_inbound_email_reply("email-1")
        self.assertEqual(again["status"], "skipped")
        self.assertEqual(service.send_email.call_count, 1)

    def test_task_skips_email_already_being_processed(self):
        cache.add("email_replies:processing:email-1", True, 60)
        service = self._service(_received_email(self.thread))
        with patch("api.email_replies.tasks.EmailService", return_value=service):
            result = process_inbound_email_reply("email-1")
        self.assertEqual(result["status"], "skipped")
        service.get_received_email.assert_not_called()
        self.assertTrue(cache.get("email_replies:processing:email-1"))

    def test_task_does_not_email_when_agent_fails(self):
        service = self._service(_received_email(self.thread))
        with (
            patch("api.email_replies.tasks.EmailService", return_value=service),
            patch(
                "api.ai_layers.tasks.conversation_agent_task",
                return_value={"status": "error", "error": "boom"},
            ),
        ):
            result = process_inbound_email_reply("email-1")
        self.assertEqual(result["status"], "agent_incomplete")
        service.send_email.assert_not_called()


@override_settings(RESEND_FROM_DOMAIN="mail.masscer.ai")
class SendEmailCreatesThreadTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.owner = User.objects.create_user(
            username="se-owner", email="owner@example.com", password="x"
        )
        self.org = Organization.objects.create(name="Send Org", owner=self.owner)
        self.agent = Agent.objects.create(
            name="Holly", slug="holly", salute="Hi", organization=self.org
        )
        self.conversation = Conversation.objects.create(user=self.owner, organization=self.org)

    def test_send_email_sets_reply_to_with_thread_token(self):
        from api.ai_layers.tools.send_email import EmailRecipient, _send_email_impl

        service = MagicMock()
        with patch("api.ai_layers.tools.send_email.EmailService", return_value=service):
            _send_email_impl(
                subject="Weekly report",
                html="<p>Report</p>",
                recipients=[EmailRecipient(type="user", identifier=self.owner.id)],
                attachment_ids=[],
                conversation_id=str(self.conversation.id),
                user_id=self.owner.id,
                agent_slug="holly",
                organization_id=self.org.id,
            )

        thread = EmailThread.objects.get()
        self.assertEqual(thread.recipient_user_ids, [self.owner.id])
        self.assertEqual(thread.source_conversation, self.conversation)
        self.assertEqual(thread.created_by, self.owner)
        self.assertEqual(
            service.send_email.call_args.kwargs["reply_to"],
            f"holly+{thread.token}@mail.masscer.ai",
        )
