from django.contrib.auth.models import User
from django.test import TestCase

from api.authenticate.models import Organization
from api.compliance.document_extraction.fill_form_tool import (
    apply_extraction_to_form,
    fill_form_variable_impl,
)
from api.compliance.models import PLDEntity
from api.compliance.tests import _bootstrap

_ACTA = {
    "controllers": [
        {
            "name": "Rodrigo Salas Ibarra",
            "rfc": "SAIR800101AB1",
            "ownership_percentage": "80%",
            "reason": "Posee 48 de las 60 acciones.",
        }
    ]
}


class ActaControllersTests(TestCase):
    def setUp(self):
        _bootstrap()
        owner = User.objects.create_user(username="acta-owner", password="x")
        self.org = Organization.objects.create(
            name="Acta Org", owner=owner, pld_access_enabled=True
        )

    def _entity(self, controllers):
        return PLDEntity.objects.create(
            organization=self.org,
            person_type="persona_moral",
            relationship="cliente",
            email="acta@example.com",
            metadata={"legal_name": "Acta SA", "controllers": controllers},
        )

    def _controllers(self, entity):
        entity.refresh_from_db()
        return entity.metadata.get("controllers") or []

    def test_other_person_in_acta_leaves_typed_controller_alone(self):
        entity = self._entity(
            [{"name": "Lucía Fernanda Mora Ruiz", "ownership_percentage": "80%"}]
        )

        apply_extraction_to_form(entity, "acta_constitutiva", _ACTA)

        [row] = self._controllers(entity)
        self.assertEqual(row["name"], "Lucía Fernanda Mora Ruiz")
        self.assertFalse(row.get("rfc"))

    def test_same_person_fills_only_empty_fields(self):
        entity = self._entity(
            [{"name": "SALAS IBARRA RODRIGO", "reason": "Socio mayoritario"}]
        )

        apply_extraction_to_form(entity, "acta_constitutiva", _ACTA)

        [row] = self._controllers(entity)
        self.assertEqual(row["name"], "SALAS IBARRA RODRIGO")
        self.assertEqual(row["rfc"], "SAIR800101AB1")
        self.assertEqual(row["ownership_percentage"], "80%")
        self.assertEqual(row["reason"], "Socio mayoritario")

    def test_empty_form_takes_controllers_from_acta(self):
        entity = self._entity([])

        apply_extraction_to_form(entity, "acta_constitutiva", _ACTA)

        [row] = self._controllers(entity)
        self.assertEqual(row["name"], "Rodrigo Salas Ibarra")
        self.assertEqual(row["rfc"], "SAIR800101AB1")

    def test_document_agent_cannot_write_controllers_from_acta_scope(self):
        entity = self._entity([{"name": "Lucía Fernanda Mora Ruiz"}])

        result = fill_form_variable_impl(
            entity, "controllers.0.rfc", "SAIR800101AB1", scope="entity"
        )

        self.assertFalse(result.filled)
        self.assertEqual(result.message, "out of scope")
