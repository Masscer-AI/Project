from datetime import UTC, datetime
from types import SimpleNamespace

from django.test import SimpleTestCase

from api.compliance.packet.pdf import _mexico_time, _ppe_lines


class PacketPromptTests(SimpleTestCase):
    def test_pep_section_says_when_no_pep_check_ran(self):
        entity = SimpleNamespace(ppe_screening_enabled=False)

        self.assertIn("No se consultó", _ppe_lines(entity)[0])

    def test_pep_section_lists_each_checked_person(self):
        expedient = SimpleNamespace(
            ppe_status="succeeded",
            ppe_payload={"checks": [{"name": "Lucía Mora", "role": "representante", "hit_count": 0}]},
        )
        entity = SimpleNamespace(
            ppe_screening_enabled=True, current_expedient=lambda: expedient
        )

        self.assertEqual(
            _ppe_lines(entity), ["- Lucía Mora (representante legal): 0 coincidencias PEP"]
        )

    def test_screening_time_is_central_mexico(self):
        value = datetime(2026, 12, 23, 23, 47, tzinfo=UTC)

        self.assertEqual(_mexico_time(value), "23/12/2026 17:47 (hora del centro de México)")
