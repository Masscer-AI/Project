from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from api.authenticate.models import Organization
from api.compliance.tests import _bootstrap

_DECLARED = {
    "declares_pep": False,
    "third_party_payments": False,
    "foreign_operations": False,
    "vulnerable_activity_fraction": "none",
}


class ScreeningReviewTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        from api.authenticate.models import Token, UserProfile

        _bootstrap()
        self.owner = User.objects.create_user(
            username="review-owner",
            email="reviewer@test.com",
            password="x",
            first_name="Rita",
            last_name="Revisora",
        )
        self.org = Organization.objects.create(
            name="Review Org", owner=self.owner, pld_access_enabled=True
        )
        UserProfile.objects.update_or_create(
            user=self.owner, defaults={"organization": self.org}
        )
        self.token = Token.objects.create(user=self.owner)
        self.client = APIClient()

    def _entity_in_review(self, metadata=None):
        from api.compliance.models import PLDEntity

        created = self.client.post(
            "/v1/compliance/entities/",
            {
                "person_type": "persona_moral",
                "relationship": "cliente",
                "email": "client@example.com",
                "metadata": {"legal_name": "Review SA", **(metadata or {})},
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        entity = PLDEntity.objects.get(pk=created.json()["id"])
        expedient = entity.expedients.get()
        expedient.status = "cross_reference"
        expedient.screening_status = "succeeded"
        expedient.screening_payload = {
            "verdict": "human_review",
            "human_notes": "Falta el RFC de la representante",
            "hits": [],
        }
        expedient.save()
        return entity, expedient

    def _post(self, entity, path, body):
        return self.client.post(
            f"/v1/compliance/entities/{entity.id}/{path}/",
            body,
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )

    @patch("api.compliance.tasks.dispatch_identification_packet.delay")
    def test_approval_waits_for_risk_declarations(self, dispatch):
        entity, _ = self._entity_in_review()

        response = self._post(entity, "screening-approval", {})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["screening_verdict"], "clear")
        dispatch.assert_not_called()

    @patch("api.compliance.tasks.dispatch_identification_packet.delay")
    def test_approval_with_comment_is_recorded(self, dispatch):
        entity, expedient = self._entity_in_review(_DECLARED)

        response = self._post(
            entity, "screening-approval", {"comment": "El RFC está en la constancia."}
        )

        self.assertEqual(response.status_code, 200)
        reviews = response.json()["screening_reviews"]
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["decision"], "approved")
        self.assertEqual(reviews[0]["comment"], "El RFC está en la constancia.")
        self.assertEqual(reviews[0]["reviewer"]["name"], "Rita Revisora")
        self.assertEqual(reviews[0]["reviewer"]["email"], "reviewer@test.com")
        expedient.refresh_from_db()
        self.assertEqual(expedient.screening_reviews, reviews)
        dispatch.assert_called_once_with(str(expedient.id))

    def test_approval_comment_too_long_is_refused(self):
        entity, expedient = self._entity_in_review()

        response = self._post(entity, "screening-approval", {"comment": "x" * 401})

        self.assertEqual(response.status_code, 400)
        expedient.refresh_from_db()
        self.assertEqual(expedient.screening_payload["verdict"], "human_review")

    @patch("api.utils.email_service.EmailService.send_email")
    def test_information_request_opens_clarification_and_emails(self, send_email):
        from api.compliance.models import PLDClarificationRequest

        entity, expedient = self._entity_in_review()
        message = "Sube la constancia fiscal de Jessica Paola Arias Guzmán."

        response = self._post(entity, "screening-info-request", {"message": message})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["screening_verdict"], "human_review")
        self.assertIn("screening_clarification_open", body["reasons"])
        self.assertEqual(body["screening_reviews"][0]["decision"], "info_requested")
        self.assertEqual(body["screening_requests"][0]["prompt"], message)
        self.assertEqual(body["screening_requests"][0]["status"], "open")
        item = PLDClarificationRequest.objects.get(expedient=expedient)
        self.assertEqual(item.stage, "screening")
        self.assertEqual(item.answer_type, "either")
        self.assertEqual(body["screening_reviews"][0]["request_id"], str(item.id))
        kwargs = send_email.call_args.kwargs
        self.assertEqual(kwargs["to"], "client@example.com")
        self.assertIn("Review Org", kwargs["subject"])
        self.assertIn("Jessica Paola Arias Guzmán", kwargs["html"])
        self.assertIn("/pld/expediente", kwargs["html"])

    @patch(
        "api.utils.email_service.EmailService.send_email",
        side_effect=RuntimeError("down"),
    )
    def test_information_request_rolls_back_when_email_fails(self, _send):
        entity, expedient = self._entity_in_review()

        response = self._post(entity, "screening-info-request", {"message": "Falta algo"})

        self.assertEqual(response.status_code, 500)
        expedient.refresh_from_db()
        self.assertEqual(expedient.screening_reviews, [])
        self.assertFalse(expedient.clarification_requests.exists())

    @patch("api.utils.email_service.EmailService.send_email")
    def test_information_request_needs_message_and_review(self, send_email):
        entity, expedient = self._entity_in_review()

        empty = self._post(entity, "screening-info-request", {"message": "  "})
        self.assertEqual(empty.status_code, 400)

        expedient.screening_payload = {"verdict": "clear"}
        expedient.save()
        closed = self._post(entity, "screening-info-request", {"message": "Falta algo"})
        self.assertEqual(closed.status_code, 409)
        send_email.assert_not_called()

    @patch("api.compliance.tasks.screen_pld_expedient.delay")
    @patch("api.utils.email_service.EmailService.send_email")
    def test_answered_request_runs_screening_again(self, _send, screen):
        from api.compliance.clarifications import mark_answered, maybe_resume_stage

        entity, expedient = self._entity_in_review()
        self._post(entity, "screening-info-request", {"message": "Falta algo"})
        item = expedient.clarification_requests.get()

        mark_answered(item, text="Aquí está")
        maybe_resume_stage(expedient)

        screen.assert_called_once_with(str(expedient.id))

    @patch("api.utils.email_service.EmailService.send_email")
    def test_bundle_includes_review_report(self, _send):
        from api.compliance.packet.pdf import build_review_report_pdf

        entity, expedient = self._entity_in_review()
        self.assertIsNone(build_review_report_pdf(entity, expedient))

        self._post(entity, "screening-info-request", {"message": "Falta algo"})
        expedient.refresh_from_db()

        self.assertTrue(build_review_report_pdf(entity, expedient).startswith(b"%PDF"))
