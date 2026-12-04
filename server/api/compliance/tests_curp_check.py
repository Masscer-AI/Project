from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings

from api.authenticate.models import Organization, UserProfile
from api.compliance.curp_check import (
    compare_names,
    curps_from_payload,
    normalize_curp,
    validate_document,
)
from api.compliance.models import (
    PLDEntity,
    PLDExpedient,
    PLDExpedientDocument,
    PLDExpedientStatus,
    PLDPersonType,
    PLDRelationship,
)
from api.compliance.screening.agents import _document_rows
from api.compliance.tests import _bootstrap


def _json_response(status, payload, ok=None):
    response = MagicMock()
    response.status_code = status
    response.ok = status < 400 if ok is None else ok
    response.text = "body"
    response.content = b"{}"
    response.json.return_value = payload
    return response


class CurpCheckHelpersTests(SimpleTestCase):
    def test_normalize_and_extract(self):
        self.assertEqual(normalize_curp(" loaa800101mdfxxx09 "), "LOAA800101MDFXXX09")
        self.assertEqual(normalize_curp("short"), "")
        rows = curps_from_payload(
            {
                "holders": [
                    {"curp": "LOAA800101MDFXXX09", "full_name": "Ana Lopez"},
                    {"curp": "loaa800101mdfxxx09", "full_name": "dup"},
                    {"curp": "REBR831016MTCYQL04", "given_names": "Rosa", "surnames": "Reyes"},
                ]
            },
            "curp_socios",
        )
        self.assertEqual(
            [row["curp"] for row in rows],
            ["LOAA800101MDFXXX09", "REBR831016MTCYQL04"],
        )
        self.assertEqual(compare_names("Ana López", "ANA LOPEZ"), "match")
        self.assertEqual(compare_names("Ana Lopez", "Rosa Reyes"), "mismatch")
        self.assertEqual(compare_names("", "Ana"), "unchecked")


class CurpCheckTaskTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.owner = User.objects.create_user(
            username="curp-check-owner",
            email="curp-check@test.com",
            password="x",
        )
        self.org = Organization.objects.create(
            name="CURP Org",
            owner=self.owner,
            pld_access_enabled=True,
        )
        UserProfile.objects.update_or_create(
            user=self.owner, defaults={"organization": self.org}
        )
        self.entity = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_FISICA,
            relationship=PLDRelationship.CLIENTE,
            email="ana@example.com",
            metadata={"name": "Ana Lopez"},
        )
        self.expedient = PLDExpedient.objects.create(
            organization=self.org,
            entity=self.entity,
            status=PLDExpedientStatus.DOCUMENT_COLLECTION,
        )

    def _doc(self, *, slot="curp", kind="curp", payload=None, curp_check=None):
        return PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key=slot,
            document_kind=kind,
            original_filename="curp.pdf",
            extracted_payload=payload or {"curp": "LOAA800101MDFXXX09", "full_name": "Ana Lopez"},
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
            curp_check=curp_check or {},
        )

    @override_settings(SUMA_CLIENT_ID="", SUMA_CLIENT_SECRET="")
    def test_skips_when_secret_missing(self):
        doc = self._doc()
        payload = validate_document(doc)
        self.assertEqual(payload["status"], "skipped")
        doc.refresh_from_db()
        self.assertEqual(doc.curp_check["status"], "skipped")
        self.assertEqual(doc.extraction_status, PLDExpedientDocument.ExtractionStatus.SUCCEEDED)

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_valid_curp_and_name_match(self, post):
        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            _json_response(
                201,
                {
                    "estatus": "OK",
                    "claveMensaje": "0",
                    "codigoValidacion": "ABC123",
                    "nombre": "ANA",
                    "apellidoPaterno": "LOPEZ",
                    "apellidoMaterno": "",
                    "fechaNacimiento": "1980-01-01",
                    "estatusCurp": "RCN",
                    "estatusCurpDesc": "ok",
                },
            ),
        ]
        doc = self._doc()
        payload = validate_document(doc)
        self.assertEqual(payload["status"], "succeeded")
        row = payload["results"][0]
        self.assertEqual(row["claveMensaje"], "0")
        self.assertEqual(row["codigoValidacion"], "ABC123")
        self.assertEqual(row["name_match"], "match")
        self.assertEqual(doc.extraction_status, PLDExpedientDocument.ExtractionStatus.SUCCEEDED)
        login, curp_call = post.call_args_list
        self.assertIn("/auth/token", login.args[0])
        self.assertEqual(login.kwargs["data"]["grant_type"], "client_credentials")
        self.assertEqual(login.kwargs["data"]["audience"], "veridocid")
        self.assertIn("/gov/curp", curp_call.args[0])

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_http_400_curp_format_is_clave_4(self, post):
        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            _json_response(
                400,
                {
                    "error": {
                        "message": ["curp format is invalid"],
                        "error": "Bad Request",
                        "statusCode": 400,
                    }
                },
            ),
        ]
        doc = self._doc(payload={"curp": "XXXX010101XXXXXX01", "full_name": "Ana"})
        payload = validate_document(doc)
        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["results"][0]["claveMensaje"], "4")
        self.assertEqual(doc.extraction_status, PLDExpedientDocument.ExtractionStatus.SUCCEEDED)

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_clave_3_is_invalid_not_failed_extraction(self, post):
        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            _json_response(201, {"estatus": "Error", "claveMensaje": "3", "mensaje": "CURP no valido"}),
        ]
        doc = self._doc()
        payload = validate_document(doc)
        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["results"][0]["claveMensaje"], "3")
        self.assertEqual(doc.extraction_status, PLDExpedientDocument.ExtractionStatus.SUCCEEDED)

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_clave_1_is_stored_and_can_retry(self, post):
        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            _json_response(201, {"estatus": "Error", "claveMensaje": "1", "mensaje": "RENAPO no disponible"}),
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            _json_response(
                201,
                {
                    "estatus": "OK",
                    "claveMensaje": "0",
                    "nombre": "ANA",
                    "apellidoPaterno": "LOPEZ",
                    "codigoValidacion": "RETRY",
                },
            ),
        ]
        doc = self._doc()
        first = validate_document(doc)
        self.assertEqual(first["results"][0]["claveMensaje"], "1")
        second = validate_document(doc)
        self.assertEqual(second["results"][0]["claveMensaje"], "0")
        self.assertEqual(second["results"][0]["codigoValidacion"], "RETRY")

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_deduplicates_curp_on_same_expedient(self, post):
        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            _json_response(
                201,
                {
                    "estatus": "OK",
                    "claveMensaje": "0",
                    "nombre": "ANA",
                    "apellidoPaterno": "LOPEZ",
                    "codigoValidacion": "ONCE",
                },
            ),
        ]
        first = self._doc(slot="curp")
        validate_document(first)
        second = self._doc(
            slot="curp_representante",
            kind="curp_representante",
            payload={"curp": "LOAA800101MDFXXX09", "full_name": "Otra Persona"},
        )
        payload = validate_document(second)
        self.assertEqual(payload["results"][0]["codigoValidacion"], "ONCE")
        self.assertEqual(payload["results"][0]["name_match"], "mismatch")
        self.assertEqual(len(post.call_args_list), 2)

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_socios_holders(self, post):
        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            _json_response(201, {"estatus": "OK", "claveMensaje": "0", "nombre": "ANA", "apellidoPaterno": "LOPEZ"}),
            _json_response(201, {"estatus": "Error", "claveMensaje": "3"}),
        ]
        doc = self._doc(
            slot="curp_socios",
            kind="curp_socios",
            payload={
                "holders": [
                    {"curp": "LOAA800101MDFXXX09", "full_name": "Ana Lopez"},
                    {"curp": "REBR831016MTCYQL04", "full_name": "Rosa Reyes"},
                ]
            },
        )
        payload = validate_document(doc)
        self.assertEqual(len(payload["results"]), 2)
        self.assertEqual(payload["results"][0]["claveMensaje"], "0")
        self.assertEqual(payload["results"][1]["claveMensaje"], "3")

    def test_document_payload_and_screening_rows_include_curp_check(self):
        from api.compliance.views import _document_payload, _my_expedient_row

        doc = self._doc(
            curp_check={
                "status": "succeeded",
                "results": [{"curp": "LOAA800101MDFXXX09", "claveMensaje": "0"}],
            }
        )
        payload = _document_payload(doc)
        self.assertEqual(payload["curp_check"]["status"], "succeeded")
        slot = next(
            row
            for row in _my_expedient_row(self.entity)["document_slots"]
            if row["slot_key"] == "curp"
        )
        self.assertEqual(slot["document"]["curp_check"]["status"], "succeeded")
        rows = _document_rows(self.entity)
        curp_row = next(row for row in rows if row["slot_key"] == "curp")
        self.assertEqual(curp_row["curp_check"]["status"], "succeeded")

    @patch("api.compliance.tasks.validate_pld_curp.delay")
    @patch("api.ai_layers.agent_loop.AgentLoop.create")
    def test_extraction_enqueues_curp_check(self, create_loop, delay):
        from django.core.files.base import ContentFile

        from api.ai_layers.agent_loop import AgentLoopResult
        from api.compliance.document_extraction.schemas import CurpExtraction
        from api.compliance.tasks import extract_pld_expedient_document

        doc = PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="curp",
            document_kind="curp",
            original_filename="curp.pdf",
            content_type="application/pdf",
            file_size=8,
            extraction_status=PLDExpedientDocument.ExtractionStatus.PENDING,
        )
        doc.file.save("curp.pdf", ContentFile(b"%PDF-1.4"), save=True)
        loop = create_loop.return_value
        loop.run.return_value = AgentLoopResult(
            output=CurpExtraction(curp="LOAA800101MDFXXX09", full_name="Ana Lopez"),
            messages=[],
            iterations=1,
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )
        extract_pld_expedient_document(str(doc.id))
        delay.assert_called_once_with(str(doc.id))
        doc.refresh_from_db()
        self.assertEqual(doc.extraction_status, PLDExpedientDocument.ExtractionStatus.SUCCEEDED)
        self.assertEqual(doc.extracted_payload.get("curp"), "LOAA800101MDFXXX09")

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_read_timeout_stays_pending(self, post):
        from requests.exceptions import ReadTimeout

        from api.compliance.suma_client import SumaRetryableError

        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            ReadTimeout("read timed out"),
        ]
        doc = self._doc()
        with self.assertRaises(SumaRetryableError):
            validate_document(doc)
        doc.refresh_from_db()
        self.assertEqual(doc.curp_check["status"], "pending")
        self.assertEqual(doc.curp_check["error"], "")
