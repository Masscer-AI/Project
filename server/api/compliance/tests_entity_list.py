"""The counterparty list names every entity, the organization's own one included."""

from __future__ import annotations

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from api.ai_layers.models import LanguageModel
from api.authenticate.models import Organization, Token, UserProfile
from api.compliance.models import PLDEntity, PLDPersonType
from api.consumption.models import Currency
from api.providers.models import AIProvider


class EntityDisplayNameTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        provider, _ = AIProvider.objects.get_or_create(name="OpenAI-list")
        LanguageModel.objects.get_or_create(
            slug="gpt-list", defaults={"provider": provider, "name": "GPT List"}
        )
        self.owner = User.objects.create_user(
            username="list-owner", email="list-owner@test.com", password="x"
        )
        self.org = Organization.objects.create(
            name="Lista Org", owner=self.owner, pld_access_enabled=True
        )
        UserProfile.objects.update_or_create(user=self.owner, defaults={"organization": self.org})
        self.token = Token.objects.create(user=self.owner)
        self.client = APIClient()

    def _names(self):
        response = self.client.get(
            "/v1/compliance/entities/", HTTP_AUTHORIZATION=f"Token {self.token.key}"
        )
        self.assertEqual(response.status_code, 200)
        return {row["relationship"]: row["display_name"] for row in response.json()["results"]}

    def test_entities_without_a_name_fall_back_to_the_organization_or_email(self):
        PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=None,
            user=self.owner,
            metadata={},
        )
        PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship="cliente",
            email="cliente@example.com",
            metadata={},
        )
        self.assertEqual(self._names(), {None: "Lista Org", "cliente": "cliente@example.com"})

    def test_a_legal_name_wins(self):
        PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=None,
            user=self.owner,
            metadata={"legal_name": "Lista Org SA de CV"},
        )
        self.assertEqual(self._names(), {None: "Lista Org SA de CV"})
