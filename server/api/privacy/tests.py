import re
from pathlib import Path

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from pydantic import BaseModel
from rest_framework.test import APIClient

from api.privacy.gate import Gate, responses_create
from api.privacy.scope import (
    pop_anonymization_log,
    store_anonymization_log,
    using_privacy_organization,
)

_RAW_CALLS = (
    ".responses.create(",
    ".models.generate_content(",
    ".models.generate_content_stream(",
    ".images.generate(",
    ".images.edit(",
    ".chat.completions.create(",
    ".models.generate_videos(",
    ".interactions.create(",
)

_INE_SAMPLE = (
    "Example: IDMEX1726181815<<0485005767038. "
    "The first 9 of those 10 digits are the CIC: 172618181. "
    "The 13 digits after << are the OCR: 0485005767038."
)


class _OutMessage(BaseModel):
    text: str
    arguments: str


class _Out(BaseModel):
    output_text: str
    output: list[_OutMessage]


class _Responses:
    def __init__(self, box):
        self.box = box

    def create(self, **kwargs):
        self.box["seen"] = kwargs
        text = kwargs["input"][0]["content"]
        token = re.search(r"\[RFC_\d+\]", text).group(0)
        return _Out(
            output_text=text,
            output=[_OutMessage(text=text, arguments='{"rfc": "%s"}' % token)],
        )


class _Client:
    def __init__(self):
        self.box = {}
        self.responses = _Responses(self.box)


class PrivacyGateTests(SimpleTestCase):
    def test_masks_identifiers_and_restores_them(self):
        gate = Gate()
        raw = (
            "Ana ana@example.com CURP GODE561231HDFRRN00 "
            "RFC GODE561231GR8 y GODE-561231-GR8 "
            "clave RYRQBL83101627M000 CLABE 002180000118359710 "
            "tarjeta 4242 4242 4242 4242 tel +52 55 1234 5678 y 55 1234 5678 "
            "generico XAXX010101000"
        )
        masked = gate.redact(raw)
        self.assertNotIn("ana@example.com", masked)
        self.assertNotIn("GODE561231HDFRRN00", masked)
        self.assertNotIn("GODE561231GR8", masked)
        self.assertNotIn("GODE-561231-GR8", masked)
        self.assertNotIn("RYRQBL83101627M000", masked)
        self.assertNotIn("002180000118359710", masked)
        self.assertNotIn("4242 4242 4242 4242", masked)
        self.assertNotIn("+52 55 1234 5678", masked)
        self.assertNotIn("55 1234 5678", masked)
        self.assertNotIn("XAXX010101000", masked)
        self.assertIn("[EMAIL_1]", masked)
        self.assertIn("[CURP_1]", masked)
        self.assertIn("[RFC_1]", masked)
        self.assertIn("[RFC_2]", masked)
        self.assertIn("[CLAVE_1]", masked)
        self.assertIn("[CLABE_1]", masked)
        self.assertIn("[CARD_1]", masked)
        self.assertEqual(masked.count("[PHONE_1]"), 1)
        self.assertIn("[PHONE_2]", masked)
        self.assertEqual(gate.restore(masked), raw)

    def test_leaves_instruction_examples_and_invalid_ids(self):
        gate = Gate()
        raw = (
            f"{_INE_SAMPLE} cuenta 1234567890 folio 0034567890 "
            "pago 221231 del mes, item201231, CLABE 002180000118359711, "
            "2024-12-22 10:30:00, 1734868200, 25 30 45 60 75 80, "
            "550e8400-e29b-41d4-a716-446655440000, total $5,512,345.67"
        )
        self.assertIs(gate.redact(raw), raw)

    def _assert_masked(self, raw, kind, hidden=None):
        gate = Gate()
        masked = gate.redact(raw)
        self.assertIn(f"[{kind}_1]", masked, raw)
        self.assertNotIn(hidden or raw, masked)
        self.assertEqual(gate.restore(masked), raw)

    def test_masks_phones_in_the_formats_people_write(self):
        for phone in (
            "5512345678",
            "811 234 5678",
            "811-234-5678",
            "811.234.5678",
            "(811) 234 5678",
            "55 12 34 56 78",
            "55 1234 5678",
            "(55) 1234-5678",
            "5215512345678",
            "+525512345678",
        ):
            self._assert_masked(f"cel {phone}.", "PHONE", phone)
        self._assert_masked("https://wa.me/5215512345678", "PHONE", "5215512345678")

    def test_masks_ids_whose_check_digit_does_not_match(self):
        self._assert_masked("rfc LOPA800101XX1", "RFC", "LOPA800101XX1")
        self._assert_masked("rfc GODE-561231-GR9", "RFC", "GODE-561231-GR9")
        self._assert_masked("curp GODE561231HDFRRN09", "CURP", "GODE561231HDFRRN09")
        self._assert_masked("RFC GODE561231 sin homoclave", "RFC", "GODE561231")
        self._assert_masked("RFCGODE561231GR8", "RFC", "GODE561231GR8")

    def test_masks_bank_numbers_written_with_separators(self):
        self._assert_masked("CLABE 002 180 0001 1835971 0", "CLABE", "002 180 0001 1835971 0")
        self._assert_masked("CLABE 002-180-000118359710", "CLABE", "002-180-000118359710")
        self._assert_masked("amex 3782 822463 10005", "CARD", "3782 822463 10005")
        self._assert_masked("visa 4242.4242.4242.4242", "CARD", "4242.4242.4242.4242")

    def test_masks_emails_with_accents_or_an_encoded_at_sign(self):
        for email in (
            "josé.peña@correo.mx",
            "ana%40example.com",
            "ana&#64;example.com",
        ):
            self._assert_masked(f"correo {email}", "EMAIL", email)

    def test_masks_ids_hidden_by_invisible_or_wide_characters(self):
        self._assert_masked("RFC GODE561231\u200bGR8", "RFC", "GODE561231")
        self._assert_masked("RFC ＧＯＤＥ561231ＧＲ8 ™", "RFC", "561231")
        self._assert_masked("Ana\u00a0Pérez, cel 55\u00ad12345678", "PHONE", "12345678")

    def test_text_that_looks_like_a_file_is_still_read(self):
        self._assert_masked(
            "data: el RFC del cliente es GODE561231GR8",
            "RFC",
            "GODE561231GR8",
        )
        self._assert_masked(
            "clientes/GODE561231GR8/expedientes/2024/contratos/final/version2/firmado",
            "RFC",
            "GODE561231GR8",
        )
        self._assert_masked("A" * 4096 + " ana@example.com", "EMAIL", "ana@example.com")

    def test_file_bytes_sent_as_text_are_left_alone(self):
        gate = Gate()
        for blob in (
            "data:application/pdf;base64," + "5512345678" * 10,
            "data:text/plain;charset=utf-8;base64," + "5512345678" * 10,
            "5512345678/+" * 400,
        ):
            self.assertIs(gate.redact(blob), blob)

    def test_keeps_file_bytes_and_does_not_mutate_the_caller(self):
        blob = "data:application/pdf;base64," + ("A" * 80)
        message = {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "RFC GODE561231GR8"},
                {
                    "type": "input_file",
                    "filename": "ine.pdf",
                    "file_data": blob,
                },
                {
                    "type": "image",
                    "data": "A" * 80,
                    "mime_type": "image/png",
                },
            ],
        }
        request = {"model": "gpt-4o", "input": [message]}
        gate = Gate()
        masked = gate.redact(request)
        self.assertEqual(message["content"][0]["text"], "RFC GODE561231GR8")
        self.assertEqual(masked["input"][0]["content"][0]["text"], "RFC [RFC_1]")
        self.assertEqual(masked["input"][0]["content"][1]["file_data"], blob)
        self.assertEqual(masked["input"][0]["content"][2]["data"], "A" * 80)
        self.assertEqual(gate.restore(masked["input"][0]["content"][0]["text"]), "RFC GODE561231GR8")

    def test_responses_create_restores_the_model_reply(self):
        message = {"role": "user", "content": "RFC GODE561231GR8"}
        request = {"model": "gpt-4o", "input": [message]}
        client = _Client()
        result = responses_create(client, **request)
        sent = client.box["seen"]["input"][0]["content"]
        self.assertEqual(message["content"], "RFC GODE561231GR8")
        self.assertEqual(sent, "RFC [RFC_1]")
        self.assertEqual(result.output_text, "RFC GODE561231GR8")
        self.assertEqual(result.output[0].arguments, '{"rfc": "GODE561231GR8"}')

    def test_missing_organization_stays_anonymized(self):
        message = {"role": "user", "content": "RFC GODE561231GR8"}
        client = _Client()
        with using_privacy_organization(None):
            responses_create(client, input=[message])
        self.assertEqual(client.box["seen"]["input"][0]["content"], "RFC [RFC_1]")

    def test_organization_can_send_identifiers_as_written(self):
        class _Echo:
            def __init__(self):
                self.seen = None

            def create(self, **kwargs):
                self.seen = kwargs
                return kwargs["input"]

        class _EchoClient:
            def __init__(self):
                self.responses = _Echo()

        client = _EchoClient()
        payload = [{"role": "user", "content": "RFC GODE561231GR8"}]
        with patch(
            "api.privacy.scope.organization_anonymizes_model_inputs",
            return_value=False,
        ):
            with using_privacy_organization("org-1"):
                responses_create(client, input=payload)
        self.assertEqual(client.responses.seen["input"][0]["content"], "RFC GODE561231GR8")

    def test_scope_records_what_was_replaced_and_which_files_were_skipped(self):
        class _Box:
            anonymization_log = None

        message = {
            "role": "user",
            "content": "RFC GODE561231GR8 and again GODE561231GR8",
        }
        client = _Client()
        session = _Box()
        organization_id = "11111111-1111-1111-1111-111111111111"
        with patch(
            "api.privacy.scope.organization_anonymizes_model_inputs",
            return_value=True,
        ):
            with using_privacy_organization(organization_id):
                responses_create(
                    client,
                    input=[message],
                    extra={"file_data": "data:application/pdf;base64,AAAA"},
                )
                stored = store_anonymization_log(session)
                cleared = store_anonymization_log(session)
                leftover = pop_anonymization_log()
        self.assertTrue(stored)
        self.assertFalse(cleared)
        self.assertIsNone(leftover)
        self.assertEqual(session.anonymization_log["enabled"], True)
        self.assertEqual(session.anonymization_log["organization_id"], organization_id)
        self.assertEqual(session.anonymization_log["skipped_files"], 1)
        self.assertEqual(
            session.anonymization_log["replacements"],
            [{"kind": "RFC", "value": "GODE561231GR8", "token": "[RFC_1]"}],
        )

    def test_disabled_organization_records_that_the_text_was_sent_as_written(self):
        class _Echo:
            def create(self, **kwargs):
                return kwargs["input"]

        class _EchoClient:
            def __init__(self):
                self.responses = _Echo()

        with patch(
            "api.privacy.scope.organization_anonymizes_model_inputs",
            return_value=False,
        ):
            with using_privacy_organization("org-1"):
                responses_create(
                    _EchoClient(),
                    input=[{"role": "user", "content": "RFC GODE561231GR8"}],
                )
                log = pop_anonymization_log()
        self.assertEqual(log["enabled"], False)
        self.assertEqual(log["replacements"], [])
        self.assertEqual(log["skipped_files"], 0)

    def test_tool_schema_property_named_type_does_not_stop_the_call(self):
        gate = Gate()
        payload = {
            "input": "RFC GODE561231GR8",
            "tools": [
                {
                    "type": "function",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "type": {
                                "type": "string",
                                "enum": ["user", "role"],
                                "description": "RFC GODE561231GR8",
                            }
                        },
                    },
                }
            ],
        }
        masked = gate.redact(payload)
        self.assertEqual(payload["input"], "RFC GODE561231GR8")
        self.assertEqual(masked["input"], "RFC [RFC_1]")
        self.assertEqual(
            masked["tools"][0]["parameters"]["properties"]["type"]["description"],
            "RFC [RFC_1]",
        )
        self.assertEqual(masked["tools"][0]["type"], "function")

    def test_word_document_text_is_redacted_before_the_model_sees_it(self):
        from io import BytesIO

        from docx import Document

        from api.ai_layers.tools.read_attachment import _extract_docx_text_for_model
        from api.privacy.docx_text import docx_plain_text

        doc = Document()
        doc.add_paragraph("Factura de Ana")
        table = doc.add_table(rows=1, cols=1)
        table.cell(0, 0).text = "RFC GODE561231GR8"
        doc.sections[0].header.paragraphs[0].text = "ana@example.com"
        buf = BytesIO()
        doc.save(buf)
        raw = buf.getvalue()

        text = docx_plain_text(
            raw,
            "upload.bin",
            "application/octet-stream",
        )
        self.assertIn("GODE561231GR8", text)
        self.assertIn("ana@example.com", text)
        self.assertEqual(
            _extract_docx_text_for_model(raw, "factura.docx", "application/octet-stream"),
            text,
        )
        self.assertIsNone(docx_plain_text(b"%PDF-1.4", "acta.pdf", "application/pdf"))

        client = _Client()
        with patch(
            "api.privacy.scope.organization_anonymizes_model_inputs",
            return_value=True,
        ):
            with using_privacy_organization("11111111-1111-1111-1111-111111111111"):
                responses_create(
                    client,
                    input=[{"role": "user", "content": f"Documento:\n{text}"}],
                )
        sent = client.box["seen"]["input"][0]["content"]
        self.assertNotIn("GODE561231GR8", sent)
        self.assertNotIn("ana@example.com", sent)
        self.assertIn("[RFC_1]", sent)
        self.assertIn("[EMAIL_1]", sent)

    def test_every_outbound_model_call_goes_through_the_gate(self):
        root = Path(__file__).resolve().parents[1]
        offenders = []
        for path in root.rglob("*.py"):
            rel = path.relative_to(root).as_posix()
            if rel == "privacy/gate.py" or path.name.startswith("test"):
                continue
            if "/__pycache__/" in f"/{rel}":
                continue
            text = path.read_text(encoding="utf-8")
            for call in _RAW_CALLS:
                if call in text:
                    offenders.append(f"{rel}: {call}")
        self.assertEqual(offenders, [])


class AnonymizationMapAccessTests(TestCase):
    def setUp(self):
        from api.ai_layers.models import AgentSession, LanguageModel
        from api.authenticate.models import Organization, Token, UserProfile
        from api.consumption.models import Currency
        from api.messaging.models import Conversation, Message
        from api.providers.models import AIProvider

        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        provider = AIProvider.objects.create(name="Privacy OpenAI")
        LanguageModel.objects.create(
            provider=provider,
            name="Privacy LLM",
            slug="privacy-test-llm",
        )
        self.owner = User.objects.create_user(username="privacy_owner", password="x")
        self.member = User.objects.create_user(username="privacy_member", password="x")
        self.outsider = User.objects.create_user(username="privacy_outsider", password="x")
        self.org = Organization.objects.create(name="Privacy Org", owner=self.owner)
        member_profile = UserProfile.objects.get(user=self.member)
        member_profile.organization = self.org
        member_profile.save(update_fields=["organization"])
        self.conversation = Conversation.objects.create(
            user=self.member,
            organization=self.org,
        )
        self.assistant = Message.objects.create(
            conversation=self.conversation,
            type="assistant",
            text="Restored reply",
        )
        self.rfc = "GODE561231GR8"
        AgentSession.objects.create(
            conversation=self.conversation,
            assistant_message=self.assistant,
            anonymization_log={
                "enabled": True,
                "replacements": [
                    {"kind": "RFC", "value": self.rfc, "token": "[RFC_1]"}
                ],
                "skipped_files": 1,
                "organization_id": str(self.org.id),
            },
        )
        self.owner_token = Token.objects.create(user=self.owner)
        self.member_token = Token.objects.create(user=self.member)
        self.outsider_token = Token.objects.create(user=self.outsider)
        self.client = APIClient()

    def _get(self, token):
        return self.client.get(
            "/v1/ai_layers/agent-sessions/execution-log/",
            {"assistant_message_id": self.assistant.id},
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )

    def test_owner_sees_the_map_and_a_member_does_not(self):
        owner_response = self._get(self.owner_token)
        self.assertEqual(owner_response.status_code, 200, owner_response.content)
        anonymization = owner_response.json()["sessions"][0]["anonymization"]
        self.assertEqual(anonymization["enabled"], True)
        self.assertEqual(anonymization["skipped_files"], 1)
        self.assertEqual(anonymization["replacements"][0]["value"], self.rfc)
        self.assertNotIn("organization_id", anonymization)

        member_response = self._get(self.member_token)
        self.assertEqual(member_response.status_code, 200, member_response.content)
        self.assertIsNone(member_response.json()["sessions"][0]["anonymization"])
        self.assertNotIn(self.rfc, member_response.content.decode())

        outsider_response = self._get(self.outsider_token)
        self.assertEqual(outsider_response.status_code, 403)
