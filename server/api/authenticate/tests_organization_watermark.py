import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from rest_framework.test import APIClient

from api.ai_layers.models import LanguageModel
from api.authenticate.models import Organization, Token, UserProfile
from api.consumption.models import Currency
from api.providers.models import AIProvider


def _bootstrap():
    Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
    provider, _ = AIProvider.objects.get_or_create(name="OpenAI-org-watermark")
    LanguageModel.objects.get_or_create(
        slug="gpt-org-watermark", defaults={"provider": provider, "name": "GPT Org Watermark"}
    )


class OrganizationWatermarkUpdateTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.client = APIClient()
        self.owner = User.objects.create_user(
            username="wm-owner", email="wm-owner@test.com", password="owner-password-123"
        )
        self.member = User.objects.create_user(
            username="wm-member", email="wm-member@test.com", password="member-password-123"
        )
        self.org = Organization.objects.create(name="Acme Org", owner=self.owner)
        UserProfile.objects.update_or_create(
            user=self.member, defaults={"organization": self.org, "is_active": True}
        )
        self.owner_token, _ = Token.get_or_create(user=self.owner, token_type="login")
        self.member_token, _ = Token.get_or_create(user=self.member, token_type="login")

    def _put_org(self, token, payload):
        return self.client.put(
            f"/v1/auth/organizations/{self.org.id}/",
            data=json.dumps({"name": self.org.name, "description": "", **payload}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )

    def test_owner_can_enable_watermark_with_text(self):
        response = self._put_org(
            self.owner_token, {"watermark_enabled": True, "watermark_text": "  Confidencial  "}
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["watermark_enabled"])
        self.assertEqual(response.json()["watermark_text"], "Confidencial")
        self.org.refresh_from_db()
        self.assertTrue(self.org.watermark_enabled)
        self.assertEqual(self.org.watermark_text, "Confidencial")

    def test_multipart_string_false_disables_watermark(self):
        self.org.watermark_enabled = True
        self.org.save()

        response = self.client.put(
            f"/v1/auth/organizations/{self.org.id}/",
            data=encode_multipart(
                BOUNDARY,
                {"name": self.org.name, "watermark_enabled": "false", "delete_logo": "false"},
            ),
            content_type=MULTIPART_CONTENT,
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )

        self.assertEqual(response.status_code, 200)
        self.org.refresh_from_db()
        self.assertFalse(self.org.watermark_enabled)

    def test_text_longer_than_80_characters_is_rejected(self):
        response = self._put_org(self.owner_token, {"watermark_text": "x" * 81})

        self.assertEqual(response.status_code, 400)
        self.org.refresh_from_db()
        self.assertEqual(self.org.watermark_text, "")

    def test_member_without_manage_flag_cannot_change_watermark(self):
        response = self._put_org(self.member_token, {"watermark_enabled": True})

        self.assertEqual(response.status_code, 403)
        self.org.refresh_from_db()
        self.assertFalse(self.org.watermark_enabled)

    def test_list_returns_watermark_settings(self):
        self.org.watermark_enabled = True
        self.org.watermark_text = "Borrador"
        self.org.save()

        response = self.client.get(
            "/v1/auth/organizations/", HTTP_AUTHORIZATION=f"Token {self.owner_token.key}"
        )

        self.assertEqual(response.status_code, 200)
        org_data = next(o for o in response.json() if o["id"] == str(self.org.id))
        self.assertTrue(org_data["watermark_enabled"])
        self.assertEqual(org_data["watermark_text"], "Borrador")

    def test_owner_can_save_settings_per_file_type(self):
        response = self._put_org(
            self.owner_token,
            {
                "watermark_settings": {
                    "content": "logo",
                    "image": {"mode": "visible", "position": "bottom_left", "opacity": 35},
                    "xlsx": {"mode": "metadata"},
                }
            },
        )

        self.assertEqual(response.status_code, 200)
        settings = response.json()["watermark_settings"]
        self.assertEqual(settings["content"], "logo")
        self.assertEqual(settings["image"], {"mode": "visible", "position": "bottom_left", "opacity": 35})
        self.assertEqual(settings["xlsx"], {"mode": "metadata"})
        self.assertEqual(settings["docx"], {"mode": "visible", "position": "top_right", "opacity": 60})
        self.org.refresh_from_db()
        self.assertEqual(self.org.watermark_settings, settings)

    def test_multipart_settings_arrive_as_json_text(self):
        response = self.client.put(
            f"/v1/auth/organizations/{self.org.id}/",
            data=encode_multipart(
                BOUNDARY,
                {
                    "name": self.org.name,
                    "delete_logo": "false",
                    "watermark_settings": json.dumps({"pptx": {"mode": "visible"}}),
                },
            ),
            content_type=MULTIPART_CONTENT,
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )

        self.assertEqual(response.status_code, 200)
        self.org.refresh_from_db()
        self.assertEqual(self.org.watermark_settings["pptx"], {"mode": "visible", "position": "top_right", "opacity": 60})

    def test_invalid_settings_are_rejected(self):
        for settings in ({"xlsx": {"mode": "visible"}}, {"image": {"position": "center"}}, "{not json"):
            with self.subTest(settings=settings):
                response = self._put_org(self.owner_token, {"watermark_settings": settings})

                self.assertEqual(response.status_code, 400)
        self.org.refresh_from_db()
        self.assertEqual(self.org.watermark_settings, {})

    def test_organization_without_saved_settings_returns_defaults(self):
        response = self.client.get(
            "/v1/auth/organizations/", HTTP_AUTHORIZATION=f"Token {self.owner_token.key}"
        )

        org_data = next(o for o in response.json() if o["id"] == str(self.org.id))
        self.assertEqual(org_data["watermark_settings"]["pdf"], {"mode": "visible", "position": "top_right", "opacity": 60})
        self.assertEqual(org_data["watermark_settings"]["image"]["mode"], "off")
