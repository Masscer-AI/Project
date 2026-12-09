import re
from pathlib import Path

from django.test import SimpleTestCase
from pydantic import BaseModel

from api.privacy.gate import Gate, responses_create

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
            f"{_INE_SAMPLE} cuenta 1234567890 "
            "rfc LOPA800101XX1 curp GODE561231HDFRRN09"
        )
        self.assertIs(gate.redact(raw), raw)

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
