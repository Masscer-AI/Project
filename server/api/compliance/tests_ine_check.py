from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings

from api.authenticate.models import Organization, UserProfile
from api.compliance.document_extraction.hydrate import hydrate_extraction
from api.compliance.document_extraction.schemas import OfficialIdExtraction
from api.compliance.ine_check import ine_request_fields, validate_document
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


def _json_response(status, payload):
    response = MagicMock()
    response.status_code = status
    response.ok = status < 400
    response.text = "body"
    response.content = b"{}"
    response.json.return_value = payload
    return response


class IneFieldSplitTests(SimpleTestCase):
    def test_mrz_splits_cic_and_ocr(self):
        filled = hydrate_extraction(
            OfficialIdExtraction.model_validate(
                {
                    "document_subtype": "ine",
                    "document_number": "RYRQBL83101627M000",
                    "provenances": [
                        {
                            "campo_id": "mrz",
                            "texto_origen": "IDMEX1726181815<<0485005767038",
                        },
                        {
                            "campo_id": "numero_emision",
                            "valor_extraido": "03",
                        },
                    ],
                }
            ),
            "official_id",
        )
        self.assertEqual(filled.cic, "172618181")
        self.assertEqual(filled.ocr, "0485005767038")
        self.assertEqual(filled.document_number, "0485005767038")
        self.assertEqual(filled.issue_number, "03")
        fields = ine_request_fields(filled.model_dump())
        self.assertEqual(fields["cic"], "172618181")
        self.assertEqual(fields["identificadorCiudadano"], "005767038")

    def test_clave_and_issue_number_without_reverse(self):
        fields = ine_request_fields(
            {
                "document_subtype": "ine",
                "citizen_identifier": "RYQB83101627M000",
                "issue_number": "02",
            }
        )
        self.assertEqual(fields["claveElector"], "RYQB83101627M000")
        self.assertEqual(fields["numeroEmision"], "02")

    def test_passport_is_not_sent(self):
        self.assertIsNone(
            ine_request_fields(
                {
                    "document_subtype": "passport",
                    "cic": "172618181",
                    "ocr": "0485005767038",
                }
            )
        )

    def test_missing_reverse_without_clave_is_not_sent(self):
        self.assertIsNone(
            ine_request_fields({"document_subtype": "ine", "full_name": "Ana Lopez"})
        )


class IneCheckTaskTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.owner = User.objects.create_user(
            username="ine-check-owner",
            email="ine-check@test.com",
            password="x",
        )
        self.org = Organization.objects.create(
            name="INE Org",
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

    def _doc(self, *, payload=None, kind="official_id", slot="official_id"):
        return PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key=slot,
            document_kind=kind,
            original_filename="ine.pdf",
            extracted_payload=payload
            or {
                "document_subtype": "ine",
                "cic": "172618181",
                "ocr": "0485005767038",
                "full_name": "Ana Lopez",
            },
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
        )

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_clave_3_is_valid(self, post):
        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            _json_response(
                201,
                {
                    "estatus": "Ok",
                    "claveMensaje": "3",
                    "mensaje": "Está vigente como medio de identificación y puede votar",
                    "codigoValidacion": "INE123",
                    "vigencia": "2032",
                },
            ),
        ]
        payload = validate_document(self._doc())
        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["result"]["claveMensaje"], "3")
        self.assertEqual(payload["result"]["codigoValidacion"], "INE123")
        login, call = post.call_args_list
        self.assertIn("/gov/ine", call.args[0])
        self.assertEqual(call.kwargs["json"]["cic"], "172618181")
        self.assertEqual(call.kwargs["json"]["identificadorCiudadano"], "005767038")

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_clave_0_is_mismatch(self, post):
        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            _json_response(
                201,
                {
                    "estatus": "Error",
                    "claveMensaje": "0",
                    "mensaje": "Datos incorrectos o inexistentes",
                },
            ),
        ]
        doc = self._doc()
        payload = validate_document(doc)
        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["result"]["claveMensaje"], "0")
        self.assertEqual(doc.extraction_status, PLDExpedientDocument.ExtractionStatus.SUCCEEDED)

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    def test_skips_missing_reverse(self):
        payload = validate_document(
            self._doc(payload={"document_subtype": "ine", "full_name": "Ana Lopez"})
        )
        self.assertEqual(payload["status"], "skipped")

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    def test_skips_passport(self):
        payload = validate_document(
            self._doc(
                payload={
                    "document_subtype": "passport",
                    "document_number": "G12345678",
                    "cic": "172618181",
                }
            )
        )
        self.assertEqual(payload["status"], "skipped")

    def test_document_payload_includes_ine_check(self):
        from api.compliance.views import _document_payload

        doc = self._doc()
        doc.ine_check = {
            "status": "succeeded",
            "result": {"claveMensaje": "3"},
        }
        doc.save(update_fields=["ine_check"])
        payload = _document_payload(doc)
        self.assertEqual(payload["ine_check"]["result"]["claveMensaje"], "3")
        row = next(item for item in _document_rows(self.entity) if item["slot_key"] == "official_id")
        self.assertEqual(row["ine_check"]["result"]["claveMensaje"], "3")

    @patch("api.compliance.tasks.validate_pld_ine.delay")
    @patch("api.ai_layers.agent_loop.AgentLoop.create")
    def test_extraction_enqueues_ine_check(self, create_loop, delay):
        from django.core.files.base import ContentFile

        from api.ai_layers.agent_loop import AgentLoopResult
        from api.compliance.tasks import extract_pld_expedient_document

        doc = PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="official_id",
            document_kind="official_id",
            original_filename="ine.pdf",
            content_type="application/pdf",
            file_size=8,
            extraction_status=PLDExpedientDocument.ExtractionStatus.PENDING,
        )
        doc.file.save("ine.pdf", ContentFile(b"%PDF-1.4"), save=True)
        loop = create_loop.return_value
        loop.run.return_value = AgentLoopResult(
            output=OfficialIdExtraction(
                document_subtype="ine",
                cic="172618181",
                ocr="0485005767038",
                full_name="Ana Lopez",
            ),
            messages=[],
            iterations=1,
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )
        extract_pld_expedient_document(str(doc.id))
        delay.assert_called_once_with(str(doc.id))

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
        self.assertEqual(doc.ine_check["status"], "pending")
        self.assertEqual(doc.ine_check["error"], "")

    @override_settings(SUMA_CLIENT_ID="id", SUMA_CLIENT_SECRET="secret")
    @patch("api.compliance.suma_client.requests.post")
    def test_task_retries_then_marks_unavailable(self, post):
        from celery.exceptions import Retry
        from requests.exceptions import ReadTimeout

        from api.compliance.ine_check import mark_unavailable
        from api.compliance.tasks import SUMA_RETRY_COUNTDOWNS, _run_suma_check

        class FakeTask:
            def __init__(self, retries):
                self.request = type("R", (), {"retries": retries})()

            def retry(self, exc=None, countdown=0, max_retries=2):
                raise Retry(exc=exc)

        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            ReadTimeout("read timed out"),
        ]
        doc = self._doc()
        with self.assertRaises(Retry):
            _run_suma_check(
                FakeTask(0),
                str(doc.id),
                label="INE",
                validate=validate_document,
                mark_failed=mark_unavailable,
            )
        doc.refresh_from_db()
        self.assertEqual(doc.ine_check["status"], "pending")

        post.side_effect = [
            _json_response(200, {"access_token": "tok", "expires_in": 3600}),
            ReadTimeout("read timed out"),
        ]
        _run_suma_check(
            FakeTask(len(SUMA_RETRY_COUNTDOWNS)),
            str(doc.id),
            label="INE",
            validate=validate_document,
            mark_failed=mark_unavailable,
        )
        doc.refresh_from_db()
        self.assertEqual(doc.ine_check["status"], "failed")
        self.assertEqual(doc.ine_check["error"], "suma-unavailable")
