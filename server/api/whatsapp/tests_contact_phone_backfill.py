from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from api.ai_layers.models import Agent, LanguageModel
from api.authenticate.models import Organization, Token, UserProfile
from api.consumption.models import Currency
from api.messaging.models import Conversation, Message
from api.providers.models import AIProvider
from api.whatsapp.models import WSContact, WSNumber


def _bootstrap():
    Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
    provider, _ = AIProvider.objects.get_or_create(name="Contact Backfill Provider")
    LanguageModel.objects.get_or_create(
        slug="contact-backfill-model",
        defaults={"provider": provider, "name": "Contact Backfill Model"},
    )


class ContactPhoneBackfillTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.owner = User.objects.create_user(
            username="backfill-owner",
            email="owner@example.com",
            password="pass-123456",
        )
        self.org = Organization.objects.create(name="Backfill Org", owner=self.owner)
        self.agent = Agent.objects.create(name="Backfill Agent", salute="hi")
        self.line = WSNumber.objects.create(
            organization=self.org,
            agent=self.agent,
            number="15550001000",
            platform_id="pid-backfill",
        )
        self.member = User.objects.create_user(
            username="backfill-member",
            email="ana@example.com",
            password="pass-123456",
        )
        self.member_profile = UserProfile.objects.get(user=self.member)
        self.member_profile.organization = self.org
        self.member_profile.name = "Ana Ruiz"
        self.member_profile.is_active = True
        self.member_profile.save()

        self.phone = "15552223333"
        self.contact = WSContact.objects.create(
            ws_number=self.line,
            number=self.phone,
        )

        other_owner = User.objects.create_user(
            username="backfill-other-owner",
            email="other-owner@example.com",
            password="pass-123456",
        )
        self.other_org = Organization.objects.create(
            name="Other Org", owner=other_owner
        )
        other_line = WSNumber.objects.create(
            organization=self.other_org,
            agent=self.agent,
            number="15550001001",
            platform_id="pid-backfill-other",
        )
        self.other_contact = WSContact.objects.create(
            ws_number=other_line,
            number=self.phone,
        )

        taken_line = WSNumber.objects.create(
            organization=self.org,
            agent=self.agent,
            number="15550001002",
            platform_id="pid-backfill-taken",
        )
        self.outsider = User.objects.create_user(
            username="backfill-outsider",
            email="out@example.com",
            password="pass-123456",
        )
        self.taken_contact = WSContact.objects.create(
            ws_number=taken_line,
            number=self.phone,
            user=self.outsider,
        )

        self.client = APIClient()
        self.token = Token.objects.create(user=self.owner)
        self.auth = {"HTTP_AUTHORIZATION": f"Token {self.token.key}"}

    def _save_member_phone(self):
        self.member_profile.phone_numbers = [
            {"country_code": "1", "number": "5552223333", "is_default": True}
        ]
        self.member_profile.save()

    def test_saving_a_phone_links_unlinked_contacts_on_visible_lines(self):
        self._save_member_phone()

        self.contact.refresh_from_db()
        self.other_contact.refresh_from_db()
        self.taken_contact.refresh_from_db()

        self.assertEqual(self.contact.user_id, self.member.id)
        self.assertIsNone(self.other_contact.user_id)
        self.assertEqual(self.taken_contact.user_id, self.outsider.id)

    def test_chat_names_the_member_matched_by_phone(self):
        self._save_member_phone()
        self.contact.refresh_from_db()
        self.contact.user = None
        self.contact.save(update_fields=["user"])

        conversation = Conversation.objects.create(
            user=self.owner,
            organization=self.org,
            ws_number=self.line,
            ws_contact=self.contact,
            whatsapp_user_number=self.phone,
            title="Member thread",
        )
        Message.objects.create(conversation=conversation, type="user", text="hola")

        response = self.client.get(
            f"/v1/messaging/conversations/{conversation.id}/",
            **self.auth,
        )
        self.assertEqual(response.status_code, 200, response.content)
        member = response.json()["contact_member"]
        self.assertEqual(member["name"], "Ana Ruiz")
        self.assertEqual(member["email"], "ana@example.com")
        self.assertEqual(member["username"], "backfill-member")
