from django.contrib.auth.models import User
from django.test import TestCase

from api.authenticate.models import Organization
from api.compliance.models import (
    PLDClarificationRequest,
    PLDEntity,
    PLDExpedient,
    PLDExpedientStatus,
)
from api.compliance.next_step import entity_next_step
from api.compliance.tests import _bootstrap

_DECLARED = {
    "legal_name": "Paso SA",
    "declares_pep": False,
    "third_party_payments": False,
    "foreign_operations": False,
    "vulnerable_activity_fraction": "none",
}


class EntityNextStepTests(TestCase):
    def setUp(self):
        _bootstrap()
        owner = User.objects.create_user(username="next-owner", password="x")
        self.org = Organization.objects.create(
            name="Next Org", owner=owner, pld_access_enabled=True
        )

    def _entity(self, metadata=None, **expedient):
        entity = PLDEntity.objects.create(
            organization=self.org,
            person_type="persona_moral",
            relationship="cliente",
            email="next@example.com",
            metadata=metadata or {"legal_name": "Paso SA"},
        )
        exp = PLDExpedient.objects.create(
            organization=self.org,
            entity=entity,
            status=expedient.pop("status", PLDExpedientStatus.CROSS_REFERENCE),
            screening_status=expedient.pop("screening_status", "succeeded"),
            **expedient,
        )
        return entity, exp

    def _code(self, entity, exp):
        return entity_next_step(entity, exp)["code"]

    def test_counterparty_without_invite_needs_invite(self):
        entity, exp = self._entity(status=PLDExpedientStatus.DATA_COLLECTION)
        step = entity_next_step(entity, exp)
        self.assertEqual((step["code"], step["actor"]), ("invite_not_sent", "reviewer"))

    def test_human_review_is_the_reviewers_turn(self):
        entity, exp = self._entity(screening_payload={"verdict": "human_review"})
        self.assertEqual(self._code(entity, exp), "review_needed")

    def test_open_reviewer_request_waits_for_counterparty(self):
        entity, exp = self._entity(screening_payload={"verdict": "human_review"})
        PLDClarificationRequest.objects.create(
            expedient=exp, stage="screening", prompt="Falta el RFC"
        )
        step = entity_next_step(entity, exp)
        self.assertEqual(step["code"], "waiting_answer")
        self.assertEqual(step["params"]["count"], 1)

    def test_clear_screening_waits_for_declarations(self):
        entity, exp = self._entity(
            screening_payload={"verdict": "clear"}, risk_payload={"semaphore": "green"}
        )
        self.assertEqual(self._code(entity, exp), "waiting_declarations")

    def test_packet_generation_states(self):
        entity, exp = self._entity(
            _DECLARED,
            screening_payload={"verdict": "clear"},
            risk_payload={"semaphore": "green", "packet_generation": "writing"},
        )
        self.assertEqual(self._code(entity, exp), "writing_packet")
        exp.risk_payload = {"semaphore": "green", "packet_generation": "failed"}
        self.assertEqual(self._code(entity, exp), "packet_failed")

    def test_non_green_risk_blocks_signature(self):
        entity, exp = self._entity(
            _DECLARED,
            screening_payload={"verdict": "clear"},
            risk_payload={"semaphore": "orange"},
        )
        step = entity_next_step(entity, exp)
        self.assertEqual(step["code"], "risk_blocked")
        self.assertEqual(step["params"]["semaphore"], "orange")

    def test_waiting_and_signed(self):
        entity, exp = self._entity(status=PLDExpedientStatus.WAITING_SIGN)
        step = entity_next_step(entity, exp)
        self.assertEqual((step["code"], step["actor"]), ("waiting_signature", "counterparty"))
        exp.status = PLDExpedientStatus.SIGNED
        self.assertEqual(self._code(entity, exp), "signed")
