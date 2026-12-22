from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase
from unittest.mock import patch

from api.ai_layers.models import LanguageModel
from api.ai_layers.tools.list_attachments import _list_attachments_impl
from api.ai_layers.tools.list_folio_documents import _list_folio_documents_impl
from api.ai_layers.tools.update_folio_document import _update_folio_document_impl
from api.ai_layers.tools.update_folio_status import _update_folio_status_impl
from api.authenticate.models import Organization
from api.compliance.folio import ingest_compliance_attachment
from api.compliance.models import ComplianceFolio, FolioDocument, FolioDocumentStatus, FolioStatus
from api.consumption.models import Currency
from api.messaging.attachment_access import user_can_access_attachment
from api.messaging.models import Conversation, MessageAttachment
from api.providers.models import AIProvider


def _bootstrap():
    Currency.objects.get_or_create(
        name="Compute Unit", defaults={"one_usd_is": 1000}
    )
    provider, _ = AIProvider.objects.get_or_create(name="OpenAI-folio")
    LanguageModel.objects.get_or_create(
        slug="gpt-folio",
        defaults={"provider": provider, "name": "GPT Folio"},
    )


class ComplianceFolioTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.user = User.objects.create_user(
            username="folio-user", email="folio@test.com", password="x"
        )
        self.org = Organization.objects.create(name="Folio Org", owner=self.user)
        self.compliance_conv = Conversation.objects.create(
            user=self.user,
            organization=self.org,
            title="Compliance",
            metadata={"surface": "compliance", "related_agents": []},
        )
        self.chat_conv = Conversation.objects.create(
            user=self.user,
            organization=self.org,
            title="Regular chat",
        )

    def _file_att(self, conversation, name="ine.pdf"):
        return MessageAttachment.objects.create(
            conversation=conversation,
            user=self.user,
            kind="file",
            file=ContentFile(b"%PDF-1.4", name=name),
            content_type="application/pdf",
        )

    def test_ingest_links_compliance_upload_not_regular_chat(self):
        chat_att = self._file_att(self.chat_conv, "notes.pdf")
        self.assertIsNone(ingest_compliance_attachment(chat_att, actor=self.user))
        self.assertEqual(FolioDocument.objects.count(), 0)

        att = self._file_att(self.compliance_conv)
        doc = ingest_compliance_attachment(att, actor=self.user)
        self.assertIsNotNone(doc)
        att.refresh_from_db()
        self.assertTrue(att.metadata.get("compliance"))
        self.assertIsNone(att.expires_at)
        folio = ComplianceFolio.objects.get(
            organization=self.org, subject_user=self.user
        )
        self.assertEqual(folio.status, FolioStatus.OPEN)
        self.assertEqual(doc.folio_id, folio.id)
        self.compliance_conv.refresh_from_db()
        self.assertEqual(self.compliance_conv.metadata.get("folio_id"), str(folio.id))

        again = ingest_compliance_attachment(att, actor=self.user)
        self.assertEqual(again.id, doc.id)
        self.assertEqual(FolioDocument.objects.count(), 1)

    def test_chat_agents_cannot_list_or_read_folio_files(self):
        att = self._file_att(self.compliance_conv)
        ingest_compliance_attachment(att, actor=self.user)

        listed = _list_attachments_impl(
            kind="document",
            user_id=self.user.id,
            conversation_id=str(self.chat_conv.id),
        )
        self.assertEqual(listed.attachments, [])

        self.assertFalse(
            user_can_access_attachment(
                att,
                user=self.user,
                conversation_id=str(self.chat_conv.id),
            )
        )
        self.assertFalse(
            user_can_access_attachment(
                att,
                user=self.user,
                conversation_id=str(self.compliance_conv.id),
            )
        )
        self.assertTrue(
            user_can_access_attachment(
                att,
                user=self.user,
                conversation_id=str(self.compliance_conv.id),
                include_compliance_evidence=True,
            )
        )

        listed_ok = _list_attachments_impl(
            kind="document",
            user_id=self.user.id,
            conversation_id=str(self.compliance_conv.id),
            include_compliance_evidence=True,
        )
        self.assertEqual(len(listed_ok.attachments), 1)
        self.assertEqual(listed_ok.attachments[0].attachment_id, str(att.id))

    def test_folio_tools_list_and_update(self):
        att = self._file_att(self.compliance_conv)
        doc = ingest_compliance_attachment(att, actor=self.user)

        listed = _list_folio_documents_impl(
            user_id=self.user.id, organization_id=self.org.id
        )
        self.assertEqual(listed.folio_status, FolioStatus.OPEN)
        self.assertEqual(len(listed.documents), 1)

        updated = _update_folio_document_impl(
            folio_document_id=str(doc.id),
            user_id=self.user.id,
            organization_id=self.org.id,
            document_kind="ine",
            status=FolioDocumentStatus.VALIDATED,
            notes="Legible",
        )
        self.assertTrue(updated.success)
        doc.refresh_from_db()
        self.assertEqual(doc.document_kind, "ine")
        self.assertEqual(doc.status, FolioDocumentStatus.VALIDATED)

        folio_upd = _update_folio_status_impl(
            user_id=self.user.id,
            organization_id=self.org.id,
            status=FolioStatus.IN_REVIEW,
            notes="Waiting on CSF",
        )
        self.assertEqual(folio_upd.status, FolioStatus.IN_REVIEW)
        folio = ComplianceFolio.objects.get(pk=listed.folio_id)
        self.assertEqual(folio.notes, "Waiting on CSF")


class PLDFoundationTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.user = User.objects.create_user(
            username="pld-user", email="pld@test.com", password="x"
        )
        self.org = Organization.objects.create(name="PLD Org", owner=self.user)

    def test_unique_self_entity_per_org(self):
        from django.core.exceptions import ValidationError
        from django.db import IntegrityError, transaction

        from api.compliance.models import PLDEntity, PLDPersonType

        PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=None,
        )
        with self.assertRaises((IntegrityError, ValidationError)):
            with transaction.atomic():
                PLDEntity.objects.create(
                    organization=self.org,
                    person_type=PLDPersonType.PERSONA_MORAL,
                    relationship=None,
                )

    def test_one_open_expedient_per_entity(self):
        from django.db import IntegrityError, transaction

        from api.compliance.models import (
            PLDEntity,
            PLDExpedient,
            PLDPersonType,
            PLDRelationship,
            VulnerableActivity,
        )

        self_entity = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=None,
            metadata={"legal_name": "PLD Org SA"},
        )
        client = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_FISICA,
            relationship=PLDRelationship.CLIENTE,
            metadata={"name": "Cliente Uno"},
        )
        PLDExpedient.objects.create(
            organization=self.org,
            entity=self_entity,
            vulnerable_activity=VulnerableActivity.ACTIVOS_VIRTUALES,
        )
        PLDExpedient.objects.create(
            organization=self.org,
            entity=client,
        )
        self.assertEqual(PLDExpedient.objects.filter(organization=self.org).count(), 2)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PLDExpedient.objects.create(
                    organization=self.org,
                    entity=client,
                    version=2,
                )

    def test_metadata_validation(self):
        from django.core.exceptions import ValidationError

        from api.compliance.models import PLDEntity, PLDPersonType
        from api.compliance.pld_metadata import normalize_pld_entity_metadata

        self.assertEqual(normalize_pld_entity_metadata("persona_fisica", None), {})
        self.assertEqual(normalize_pld_entity_metadata("persona_moral", {}), {})
        with self.assertRaises(ValueError):
            normalize_pld_entity_metadata("persona_moral", ["not", "an", "object"])
        with self.assertRaises(ValueError):
            normalize_pld_entity_metadata(
                "persona_moral", {"controllers": "not-a-list"}
            )

        with self.assertRaises(ValidationError):
            PLDEntity.objects.create(
                organization=self.org,
                person_type=PLDPersonType.PERSONA_MORAL,
                relationship=None,
                metadata=["bad"],
            )

    def test_document_slots_follow_person_type_and_controllers(self):
        from api.compliance.models import PLDEntity, PLDPersonType, PLDRelationship
        from api.compliance.pld_document_slots import document_slots_for_entity

        fisica = PLDEntity(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_FISICA,
            relationship=PLDRelationship.CLIENTE,
            metadata={
                "given_names": "Ana",
                "rfc": "LOAA800101XXX",
                "is_own_controller": False,
                "controllers": [{"name": "Luis Perez", "rfc": "PELJ800101XXX"}],
            },
        )
        fisica_keys = [s["slot_key"] for s in document_slots_for_entity(fisica)]
        self.assertEqual(
            fisica_keys,
            [
                "official_id",
                "curp",
                "constancia_fiscal",
                "opinion_32d",
                "comprobante_domicilio",
                "cfdi",
                "acta_nacimiento",
                "organigrama",
                "id_controlador:0",
            ],
        )
        self.assertTrue(
            next(
                s
                for s in document_slots_for_entity(fisica)
                if s["slot_key"] == "constancia_fiscal"
            )["required"]
        )

        moral = PLDEntity(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=PLDRelationship.CLIENTE,
            metadata={
                "legal_name": "ACME SA",
                "controllers": [
                    {"name": "Ana"},
                    {"name": "Luis"},
                ],
            },
        )
        moral_keys = [s["slot_key"] for s in document_slots_for_entity(moral)]
        self.assertIn("acta_constitutiva", moral_keys)
        self.assertIn("id_representante", moral_keys)
        self.assertIn("curp_representante", moral_keys)
        self.assertIn("cfdi", moral_keys)
        self.assertIn("matriz_accionaria", moral_keys)
        self.assertIn("id_controlador:0", moral_keys)
        self.assertIn("id_controlador:1", moral_keys)


class PLDEntityAPITests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        from api.authenticate.models import Token, UserProfile

        _bootstrap()
        self.owner = User.objects.create_user(
            username="pld-api-owner", email="pld-api@test.com", password="x"
        )
        self.outsider = User.objects.create_user(
            username="pld-api-out", email="pld-out@test.com", password="x"
        )
        self.org = Organization.objects.create(
            name="PLD API Org",
            owner=self.owner,
            pld_access_enabled=True,
        )
        UserProfile.objects.update_or_create(
            user=self.owner,
            defaults={"organization": self.org},
        )
        self.owner_token = Token.objects.create(user=self.owner)
        self.outsider_token = Token.objects.create(user=self.outsider)
        self.client = APIClient()

    def test_list_and_create_counterparty(self):
        from api.compliance.models import PLDEntity, PLDExpedient

        listed = self.client.get(
            "/v1/compliance/entities/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["results"], [])

        created = self.client.post(
            "/v1/compliance/entities/",
            {
                "person_type": "persona_moral",
                "relationship": "cliente",
                "email": "acme@example.com",
                "metadata": {"legal_name": "ACME SA"},
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["relationship"], "cliente")
        self.assertEqual(created.json()["email"], "acme@example.com")
        self.assertEqual(created.json()["metadata"].get("legal_name"), "ACME SA")
        self.assertIsNotNone(created.json().get("expedient"))
        self.assertEqual(PLDEntity.objects.filter(organization=self.org).count(), 1)
        self.assertEqual(PLDExpedient.objects.filter(organization=self.org).count(), 1)

        listed = self.client.get(
            "/v1/compliance/entities/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["results"]), 1)

    def test_list_includes_rfc_and_risk_reasons(self):
        from api.compliance.models import (
            PLDEntity,
            PLDExpedient,
            PLDExpedientDocument,
        )

        created = self.client.post(
            "/v1/compliance/entities/",
            {
                "person_type": "persona_moral",
                "relationship": "cliente",
                "email": "acme@example.com",
                "metadata": {"legal_name": "ACME SA", "rfc": "AAA010101AAA"},
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        entity_id = created.json()["id"]
        PLDEntity.objects.filter(pk=entity_id).update(ppe_screening_enabled=True)
        expedient = PLDExpedient.objects.get(entity_id=entity_id)
        expedient.screening_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
        expedient.screening_payload = {
            "checks": [{"role": "empresa", "rfc": "AAA010101AAA", "hit_count": 2}],
            "searches": [{"hit_count": 1}],
        }
        expedient.ppe_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
        expedient.ppe_payload = {"checks": [{"role": "representante", "hit_count": 1}]}
        expedient.risk_payload = {
            "semaphore": "orange",
            "recommended_action": "edd",
            "reasons": ["rfc_mismatch", "possible_list_match"],
        }
        expedient.save()
        PLDExpedientDocument.objects.create(
            expedient=expedient,
            slot_key="acta_constitutiva",
            document_kind="acta_constitutiva",
            original_filename="acta.pdf",
        )

        listed = self.client.get(
            "/v1/compliance/entities/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        row = listed.json()["results"][0]
        self.assertEqual(row["rfc"], "AAA010101AAA")
        self.assertEqual(
            row["expedient"]["reasons"],
            ["rfc_mismatch", "possible_list_match"],
        )

        progress = self.client.get(
            f"/v1/compliance/entities/{entity_id}/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(progress.status_code, 200)
        body = progress.json()
        self.assertEqual(body["rfc"], "AAA010101AAA")
        self.assertEqual(body["documents"]["filled"], 1)
        self.assertGreater(body["documents"]["required"], 0)
        self.assertEqual(body["screening_hit_count"], 3)
        self.assertEqual(body["ppe_hit_count"], 1)
        self.assertEqual(body["reasons"], ["rfc_mismatch", "possible_list_match"])
        self.assertEqual(body["semaphore"], "orange")
        self.assertIn(body["matrix"]["color"], {"green", "yellow", "orange", "red"})
        self.assertIsInstance(body["matrix"]["total"], (int, float))
        self.assertEqual(body["signature"]["status"], "")
        states = {step["id"]: step["state"] for step in body["steps"]}
        self.assertEqual(states["lists"], "done")
        self.assertEqual(states["pep"], "done")

        hidden = self.client.get(
            f"/v1/compliance/entities/{entity_id}/",
            HTTP_AUTHORIZATION=f"Token {self.outsider_token.key}",
        )
        self.assertEqual(hidden.status_code, 404)

    def test_create_rejects_missing_relationship(self):
        response = self.client.post(
            "/v1/compliance/entities/",
            {"person_type": "persona_fisica", "metadata": {"name": "Ana"}},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(response.status_code, 400)

    def test_list_404_without_pld_access(self):
        response = self.client.get(
            "/v1/compliance/entities/",
            HTTP_AUTHORIZATION=f"Token {self.outsider_token.key}",
        )
        self.assertEqual(response.status_code, 404)

    def test_create_rejects_missing_email(self):
        response = self.client.post(
            "/v1/compliance/entities/",
            {
                "person_type": "persona_moral",
                "relationship": "cliente",
                "metadata": {"legal_name": "No Email SA"},
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(response.status_code, 400)

    def test_delete_counterparty(self):
        from api.compliance.models import PLDEntity, PLDPersonType, PLDRelationship

        entity = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=PLDRelationship.PROVEEDOR,
            email="gone@example.com",
            metadata={"legal_name": "Gone SA"},
        )
        response = self.client.delete(
            f"/v1/compliance/entities/{entity.id}/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(PLDEntity.objects.filter(pk=entity.pk).exists())

    @patch("api.compliance.tasks.extract_pld_expedient_document.delay")
    @patch("api.compliance.views.send_pld_invite_email")
    def test_send_invite_and_register(self, send_email, extract_delay):
        from api.compliance.models import PLDInvite

        created = self.client.post(
            "/v1/compliance/entities/",
            {
                "person_type": "persona_fisica",
                "relationship": "cliente",
                "email": "counterparty@example.com",
                "metadata": {"name": "Ana"},
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        entity_id = created.json()["id"]
        invited = self.client.post(
            f"/v1/compliance/entities/{entity_id}/invite/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(invited.status_code, 200)
        send_email.assert_called_once()
        signup_url = send_email.call_args.kwargs["signup_url"]
        self.assertEqual(send_email.call_args.kwargs["person_type"], "persona_fisica")
        self.assertIn("pld_invite=", signup_url)
        raw = signup_url.split("pld_invite=", 1)[1]
        public = self.client.get(f"/v1/compliance/invites/public/?token={raw}")
        self.assertEqual(public.status_code, 200)
        self.assertTrue(public.json().get("invite_valid"))

        registered = self.client.post(
            "/v1/compliance/invites/public/",
            {
                "token": raw,
                "password": "CorrectHorse1",
                "confirm_password": "CorrectHorse1",
            },
            format="json",
        )
        self.assertEqual(registered.status_code, 201)
        invite = PLDInvite.objects.get(email="counterparty@example.com")
        self.assertEqual(invite.status, PLDInvite.Status.ACCEPTED)
        from api.authenticate.models import UserProfile

        user = User.objects.get(email="counterparty@example.com")
        profile = UserProfile.objects.get(user=user)
        self.assertIsNone(profile.organization_id)

        from api.authenticate.models import Token

        token = Token.objects.create(user=user)
        mine = self.client.get(
            "/v1/compliance/my-expedients/",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(mine.status_code, 200)
        self.assertEqual(len(mine.json()["results"]), 1)
        self.assertEqual(mine.json()["results"][0]["person_type"], "persona_fisica")
        self.assertIn("metadata", mine.json()["results"][0])
        self.assertIn("document_slots", mine.json()["results"][0])
        self.assertEqual(mine.json()["results"][0]["expedient"]["status"], "data_collection")

        entity_id = mine.json()["results"][0]["id"]
        from django.core.files.uploadedfile import SimpleUploadedFile

        too_early = self.client.post(
            f"/v1/compliance/my-expedients/{entity_id}/documents/",
            {
                "slot_key": "official_id",
                "file": SimpleUploadedFile(
                    "ine.pdf", b"%PDF-1.4", content_type="application/pdf"
                ),
            },
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(too_early.status_code, 200)

        saved = self.client.patch(
            f"/v1/compliance/my-expedients/{entity_id}/",
            {
                "metadata": {
                    "given_names": "Ana",
                    "paternal_surname": "Lopez",
                    "rfc": "LOAA800101XXX",
                    "curp": "LOAA800101MDFXXX09",
                    "nationality": "MX",
                    "address": {
                        "city": "CDMX",
                        "postal_code": "01000",
                        "country": "MX",
                    },
                    "is_own_controller": True,
                }
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["metadata"].get("given_names"), "Ana")
        self.assertEqual(saved.json()["metadata"].get("name"), "Ana Lopez")
        self.assertEqual(saved.json()["expedient"]["status"], "data_collection")

        complete = self.client.patch(
            f"/v1/compliance/my-expedients/{entity_id}/",
            {
                "metadata": {
                    "given_names": "Ana",
                    "surnames": "Lopez",
                    "date_of_birth": "1980-01-01",
                    "country_of_birth": "MX",
                    "nationality": "MX",
                    "rfc": "LOAA800101XXX",
                    "curp": "LOAA800101MDFXXX09",
                    "economic_activity": "Comercio",
                    "address": {
                        "country": "MX",
                        "postal_code": "01000",
                        "state": "Ciudad de Mexico",
                        "municipality": "Alvaro Obregon",
                        "city": "CDMX",
                        "neighborhood": "San Angel",
                        "street": "Revolucion",
                        "exterior_number": "1",
                    },
                    "identification": {
                        "document_type": "ine",
                        "document_number": "123456",
                    },
                    "is_own_controller": True,
                }
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(complete.status_code, 200)
        self.assertEqual(
            complete.json()["expedient"]["status"], "document_collection"
        )
        slot_keys = [s["slot_key"] for s in complete.json()["document_slots"]]
        self.assertIn("official_id", slot_keys)
        self.assertIn("comprobante_domicilio", slot_keys)
        self.assertTrue(
            next(s for s in complete.json()["document_slots"] if s["slot_key"] == "curp")[
                "required"
            ]
        )

        from django.core.files.uploadedfile import SimpleUploadedFile

        from api.compliance.models import PLDExpedientDocument

        bad_type = self.client.post(
            f"/v1/compliance/my-expedients/{entity_id}/documents/",
            {
                "slot_key": "official_id",
                "file": SimpleUploadedFile(
                    "id.txt", b"not a document", content_type="text/plain"
                ),
            },
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(bad_type.status_code, 400)

        uploaded = self.client.post(
            f"/v1/compliance/my-expedients/{entity_id}/documents/",
            {
                "slot_key": "official_id",
                "file": SimpleUploadedFile(
                    "ine.pdf", b"%PDF-1.4 fake", content_type="application/pdf"
                ),
            },
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(uploaded.status_code, 200)
        official = next(
            s
            for s in uploaded.json()["document_slots"]
            if s["slot_key"] == "official_id"
        )
        self.assertEqual(official["document"]["original_filename"], "ine.pdf")
        self.assertEqual(official["document"]["extraction_status"], "pending")
        extract_delay.assert_called()
        self.assertEqual(PLDExpedientDocument.objects.count(), 1)
        doc_id = official["document"]["id"]

        replaced = self.client.post(
            f"/v1/compliance/my-expedients/{entity_id}/documents/",
            {
                "slot_key": "official_id",
                "file": SimpleUploadedFile(
                    "ine2.pdf", b"%PDF-1.4 two", content_type="application/pdf"
                ),
            },
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(replaced.status_code, 200)
        self.assertEqual(PLDExpedientDocument.objects.count(), 1)
        self.assertEqual(
            next(
                s
                for s in replaced.json()["document_slots"]
                if s["slot_key"] == "official_id"
            )["document"]["original_filename"],
            "ine2.pdf",
        )

        deleted = self.client.delete(
            f"/v1/compliance/my-expedients/{entity_id}/documents/{doc_id}/",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertIsNone(
            next(
                s
                for s in deleted.json()["document_slots"]
                if s["slot_key"] == "official_id"
            )["document"]
        )

        unknown = self.client.post(
            f"/v1/compliance/my-expedients/{entity_id}/documents/",
            {
                "slot_key": "not_a_slot",
                "file": SimpleUploadedFile(
                    "ine.pdf", b"%PDF-1.4", content_type="application/pdf"
                ),
            },
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(unknown.status_code, 400)

        forbidden = self.client.patch(
            f"/v1/compliance/my-expedients/{entity_id}/",
            {"metadata": {"given_names": "Hacker"}},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(forbidden.status_code, 404)

    def test_list_404_for_member_without_compliance_flag(self):
        from api.authenticate.models import Token, UserProfile

        member = User.objects.create_user(
            username="pld-no-role", email="pld-no-role@test.com", password="x"
        )
        UserProfile.objects.update_or_create(
            user=member,
            defaults={"organization": self.org, "is_active": True},
        )
        token = Token.objects.create(user=member)
        response = self.client.get(
            "/v1/compliance/entities/",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(response.status_code, 404)

    def test_list_200_for_member_with_compliance_flag(self):
        from django.utils import timezone

        from api.authenticate.models import Role, RoleAssignment, Token, UserProfile

        member = User.objects.create_user(
            username="pld-with-role", email="pld-with-role@test.com", password="x"
        )
        UserProfile.objects.update_or_create(
            user=member,
            defaults={"organization": self.org, "is_active": True},
        )
        role = Role.objects.create(
            organization=self.org,
            name="Compliance",
            enabled=True,
            capabilities=["organization-compliance-access"],
        )
        RoleAssignment.objects.create(
            user=member,
            organization=self.org,
            role=role,
            from_date=timezone.now().date(),
        )
        token = Token.objects.create(user=member)
        response = self.client.get(
            "/v1/compliance/entities/",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"], [])

    @patch("api.compliance.postal_lookup.requests.get")
    def test_postal_lookup_fills_mexico_address(self, mock_get):
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {
            "cp": "06700",
            "estado": "Ciudad de México",
            "municipio": "Cuauhtémoc",
            "asentamientos": [
                {
                    "nombre": "Roma Norte",
                    "ciudad": "Ciudad de México",
                }
            ],
        }
        response = self.client.get(
            "/v1/compliance/postal-lookup/?country=MX&postal_code=06700",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["found"])
        self.assertEqual(payload["municipality"], "Cuauhtémoc")
        self.assertEqual(payload["city"], "Ciudad de México")
        self.assertEqual(payload["neighborhoods"], ["Roma Norte"])
        mock_get.assert_called_once()

        incomplete = self.client.get(
            "/v1/compliance/postal-lookup/?country=MX&postal_code=067",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(incomplete.status_code, 200)
        self.assertFalse(incomplete.json()["found"])

    def test_start_process_does_not_wait_for_counterparties(self):
        created = self.client.post(
            "/v1/compliance/entities/",
            {
                "person_type": "persona_moral",
                "relationship": "cliente",
                "email": "acme@example.com",
                "metadata": {"legal_name": "ACME SA"},
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(created.status_code, 201)

        started = self.client.post(
            "/v1/compliance/start-process/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(started.status_code, 200)
        self.assertIsNone(started.json()["relationship"])

        mine = self.client.get(
            "/v1/compliance/my-expedients/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(len(mine.json()["results"]), 1)
        self.assertEqual(mine.json()["results"][0]["id"], started.json()["id"])

    @patch("api.compliance.tasks.dispatch_identification_packet.delay")
    def test_approve_human_review_clears_screening_and_queues_signature(self, delay):
        from api.compliance.models import PLDEntity, PLDExpedient, PLDExpedientStatus

        created = self.client.post(
            "/v1/compliance/entities/",
            {
                "person_type": "persona_moral",
                "relationship": "proveedor",
                "email": "review@example.com",
                "metadata": {
                    "legal_name": "ACME SA",
                    "rfc": "AAA010101AAA",
                    "declares_pep": False,
                    "third_party_payments": False,
                    "foreign_operations": False,
                    "vulnerable_activity_fraction": "none",
                },
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        entity = PLDEntity.objects.get(pk=created.json()["id"])
        expedient = entity.expedients.get()
        expedient.status = PLDExpedientStatus.CROSS_REFERENCE
        expedient.screening_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
        expedient.screening_payload = {
            "verdict": "human_review",
            "human_notes": "Falta el RFC del representante",
            "hits": [],
        }
        expedient.risk_payload = {
            "semaphore": "orange",
            "reasons": ["screening_unresolved"],
            "packet_generation": "ready",
        }
        expedient.save()

        blocked = self.client.post(
            f"/v1/compliance/entities/{entity.id}/screening-approval/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.outsider_token.key}",
        )
        self.assertEqual(blocked.status_code, 404)

        approved = self.client.post(
            f"/v1/compliance/entities/{entity.id}/screening-approval/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(approved.status_code, 200)
        body = approved.json()
        self.assertEqual(body["screening_verdict"], "clear")
        self.assertEqual(body["screening_notes"], "Falta el RFC del representante")
        self.assertNotIn("screening_unresolved", body["reasons"])
        expedient.refresh_from_db()
        self.assertEqual(expedient.screening_payload["verdict"], "clear")
        self.assertEqual(expedient.risk_payload["packet_generation"], "ready")
        delay.assert_called_once_with(str(expedient.id))

        again = self.client.post(
            f"/v1/compliance/entities/{entity.id}/screening-approval/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(again.status_code, 409)


    def _signed_entity(self, relationship, name, *, signed=True):
        from api.compliance.models import (
            PLDEntity,
            PLDExpedient,
            PLDExpedientDocument,
            PLDExpedientStatus,
        )

        entity = PLDEntity.objects.create(
            organization=self.org,
            person_type="persona_moral",
            relationship=relationship,
            metadata={"legal_name": name},
        )
        expedient = PLDExpedient.objects.create(
            organization=self.org,
            entity=entity,
            status=PLDExpedientStatus.SIGNED if signed else PLDExpedientStatus.WAITING_SIGN,
        )
        doc = PLDExpedientDocument.objects.create(
            expedient=expedient,
            slot_key="acta_constitutiva",
            document_kind="acta_constitutiva",
            original_filename="acta.pdf",
            content_type="application/pdf",
        )
        doc.file.save("acta.pdf", ContentFile(b"%PDF-acta"), save=True)
        expedient.packet_file.save("packet.pdf", ContentFile(b"%PDF-draft"), save=False)
        if signed:
            expedient.signed_packet.save(
                "signed.pdf", ContentFile(b"%PDF-signed"), save=False
            )
            expedient.signed_packet_xml.save(
                "signed.xml", ContentFile(b"<xml/>"), save=False
            )
        expedient.save()
        return entity, expedient, doc

    def test_org_downloads_document_and_packet(self):
        entity, _expedient, doc = self._signed_entity("cliente", "ACME SA", signed=False)
        auth = f"Token {self.owner_token.key}"

        detail = self.client.get(
            f"/v1/compliance/entities/{entity.id}/", HTTP_AUTHORIZATION=auth
        )
        files = detail.json()["files"]
        self.assertEqual(files["documents"][0]["id"], str(doc.id))
        self.assertEqual(files["packet"], "draft")

        got = self.client.get(
            f"/v1/compliance/entities/{entity.id}/documents/{doc.id}/",
            HTTP_AUTHORIZATION=auth,
        )
        self.assertEqual(got.status_code, 200)
        self.assertEqual(b"".join(got.streaming_content), b"%PDF-acta")

        packet = self.client.get(
            f"/v1/compliance/entities/{entity.id}/packet/", HTTP_AUTHORIZATION=auth
        )
        self.assertEqual(packet.status_code, 200)
        self.assertEqual(b"".join(packet.streaming_content), b"%PDF-draft")

        outsider = self.client.get(
            f"/v1/compliance/entities/{entity.id}/documents/{doc.id}/",
            HTTP_AUTHORIZATION=f"Token {self.outsider_token.key}",
        )
        self.assertEqual(outsider.status_code, 404)

    def test_entity_bundle_includes_documents_packet_and_generation(self):
        import io
        import json
        import zipfile

        entity, expedient, _doc = self._signed_entity("cliente", "ACME SA", signed=False)
        expedient.packet_generation_payload = {
            "engine": "gamma",
            "model": "Gamma generations/from-template",
            "template_id": "g_test",
            "prompt": "Fill this expediente",
        }
        expedient.save(update_fields=["packet_generation_payload", "updated_at"])

        got = self.client.get(
            f"/v1/compliance/entities/{entity.id}/bundle/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got["Content-Type"], "application/zip")
        archive = zipfile.ZipFile(io.BytesIO(b"".join(got.streaming_content)))
        names = archive.namelist()
        self.assertIn("documentos/acta_constitutiva-acta.pdf", names)
        self.assertIn("expediente-generado.pdf", names)
        self.assertEqual(archive.read("generacion/prompt.txt"), b"Fill this expediente")
        details = json.loads(archive.read("generacion/detalles.json"))
        self.assertEqual(details["template_id"], "g_test")
        self.assertNotIn("prompt", details)

    def test_org_bundle_includes_every_entity(self):
        import io
        import zipfile

        client_entity, _exp, _doc = self._signed_entity("cliente", "ACME SA")
        own, _own_exp, _own_doc = self._signed_entity(None, "PLD API Org", signed=False)

        got = self.client.get(
            "/v1/compliance/bundle/",
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(got.status_code, 200)
        names = zipfile.ZipFile(io.BytesIO(b"".join(got.streaming_content))).namelist()
        client_folder = f"clientes/acme-sa-{str(client_entity.id)[:8]}/"
        own_folder = f"expediente-propio/pld-api-org-{str(own.id)[:8]}/"
        self.assertIn(f"{client_folder}expediente-firmado.pdf", names)
        self.assertIn(f"{client_folder}expediente-firmado.xml", names)
        self.assertIn(f"{own_folder}documentos/acta_constitutiva-acta.pdf", names)
        self.assertIn(f"{own_folder}expediente-generado.pdf", names)

        outsider = self.client.get(
            "/v1/compliance/bundle/",
            HTTP_AUTHORIZATION=f"Token {self.outsider_token.key}",
        )
        self.assertEqual(outsider.status_code, 404)


    def _compliance_member_token(self):
        from django.utils import timezone

        from api.authenticate.models import Role, RoleAssignment, Token, UserProfile

        member = User.objects.create_user(
            username="pld-matrix-member", email="pld-matrix@test.com", password="x"
        )
        UserProfile.objects.update_or_create(
            user=member,
            defaults={"organization": self.org, "is_active": True},
        )
        role = Role.objects.create(
            organization=self.org,
            name="Compliance",
            enabled=True,
            capabilities=["organization-compliance-access"],
        )
        RoleAssignment.objects.create(
            user=member,
            organization=self.org,
            role=role,
            from_date=timezone.now().date(),
        )
        return Token.objects.create(user=member)

    def test_owner_manages_matrix_profiles(self):
        auth = f"Token {self.owner_token.key}"
        matrix = self.client.get("/v1/compliance/matrix/", HTTP_AUTHORIZATION=auth).json()
        self.assertTrue(matrix["can_edit"])
        self.assertEqual(len(matrix["rows"]), 19)
        self.assertEqual(matrix["profiles"], [])

        created = self.client.post(
            "/v1/compliance/matrix/",
            {"name": "Construccion", "is_default": True},
            format="json",
            HTTP_AUTHORIZATION=auth,
        )
        self.assertEqual(created.status_code, 201)
        profile = created.json()["profiles"][0]
        self.assertTrue(profile["is_default"])
        self.assertEqual(profile["points"]["cutoff_orange"], 45)

        url = f"/v1/compliance/matrix/profiles/{profile['id']}/"
        points = dict(profile["points"], weight_geography=0)
        bad = self.client.patch(
            url, {"points": points}, format="json", HTTP_AUTHORIZATION=auth
        )
        self.assertEqual(bad.json()["error"], "weights-must-sum-100")
        points["weight_integrity"] = 24
        points["cutoff_orange"] = 55
        good = self.client.patch(
            url, {"points": points}, format="json", HTTP_AUTHORIZATION=auth
        )
        self.assertEqual(good.status_code, 200)
        self.assertEqual(good.json()["profiles"][0]["points"]["cutoff_orange"], 55)

        member = f"Token {self._compliance_member_token().key}"
        seen = self.client.get("/v1/compliance/matrix/", HTTP_AUTHORIZATION=member)
        self.assertFalse(seen.json()["can_edit"])
        denied = self.client.patch(
            url, {"name": "Otro"}, format="json", HTTP_AUTHORIZATION=member
        )
        self.assertEqual(denied.status_code, 403)

    def test_counterparty_gets_matrix_profile(self):
        from api.compliance.models import PLDEntity, PLDMatrixProfile
        from api.compliance.pld_matrix import base_points
        from api.compliance.risk.matrix_score import _points

        auth = f"Token {self.owner_token.key}"
        default = PLDMatrixProfile.objects.create(
            organization=self.org,
            name="Base org",
            is_default=True,
            points=dict(base_points(), cutoff_red=90),
        )
        other = PLDMatrixProfile.objects.create(
            organization=self.org, name="Inmobiliaria", points=base_points()
        )
        created = self.client.post(
            "/v1/compliance/entities/",
            {
                "person_type": "persona_moral",
                "relationship": "cliente",
                "email": "acme@example.com",
                "metadata": {"legal_name": "ACME SA"},
            },
            format="json",
            HTTP_AUTHORIZATION=auth,
        )
        self.assertEqual(created.json()["matrix_profile"]["id"], str(default.id))
        entity = PLDEntity.objects.get(pk=created.json()["id"])
        self.assertEqual(_points(entity)["cutoff_red"], 90)

        changed = self.client.patch(
            f"/v1/compliance/entities/{entity.id}/",
            {"matrix_profile_id": str(other.id)},
            format="json",
            HTTP_AUTHORIZATION=auth,
        )
        self.assertEqual(changed.json()["matrix_profile"]["name"], "Inmobiliaria")

        explicit = self.client.post(
            "/v1/compliance/entities/",
            {
                "person_type": "persona_moral",
                "relationship": "proveedor",
                "email": "beta@example.com",
                "matrix_profile_id": None,
                "metadata": {"legal_name": "BETA SA"},
            },
            format="json",
            HTTP_AUTHORIZATION=auth,
        )
        self.assertIsNone(explicit.json()["matrix_profile"])


class PLDDocumentExtractionTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        from api.authenticate.models import Token, UserProfile
        from api.compliance.models import (
            PLDEntity,
            PLDExpedient,
            PLDExpedientStatus,
            PLDPersonType,
            PLDRelationship,
        )

        _bootstrap()
        self.owner = User.objects.create_user(
            username="pld-extract-owner",
            email="pld-extract@test.com",
            password="x",
        )
        self.org = Organization.objects.create(
            name="PLD Extract Org",
            owner=self.owner,
            pld_access_enabled=True,
        )
        UserProfile.objects.update_or_create(
            user=self.owner,
            defaults={"organization": self.org},
        )
        self.token = Token.objects.create(user=self.owner)
        self.client = APIClient()
        self.entity = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=PLDRelationship.CLIENTE,
            user=self.owner,
            email="extract@example.com",
            metadata={
                "legal_name": "ACME SA",
                "controllers": [{"name": "Ana Lopez"}],
            },
        )
        self.expedient = PLDExpedient.objects.create(
            organization=self.org,
            entity=self.entity,
            status=PLDExpedientStatus.DOCUMENT_COLLECTION,
        )

    def test_acta_schema_round_trip(self):
        from api.compliance.document_extraction.schemas import (
            ActaConstitutivaExtraction,
            schema_for_kind,
        )

        parsed = schema_for_kind("acta_constitutiva").model_validate(
            {
                "legal_name": "ACME SA de CV",
                "shareholders": [
                    {
                        "name": "Ana Lopez",
                        "person_kind": "fisica",
                        "ownership_percentage": "60",
                    },
                    {
                        "name": "Luis Perez",
                        "ownership_percentage": "40",
                    },
                ],
                "ownership_as_of": "2020-01-15",
                "ownership_may_be_stale": True,
            }
        )
        self.assertIsInstance(parsed, ActaConstitutivaExtraction)
        self.assertEqual(parsed.shareholders[0].ownership_percentage, "60")
        self.assertEqual(len(parsed.shareholders), 2)
        with self.assertRaises(ValueError):
            schema_for_kind("unknown_kind")

    def test_official_id_schema_ignores_invented_rfc(self):
        from api.compliance.document_extraction.schemas import OfficialIdExtraction

        parsed = OfficialIdExtraction.model_validate(
            {
                "document_subtype": "ine",
                "full_name": "Ana Lopez",
                "curp": "LOAA800101MDFXXX09",
                "rfc": "SHOULD-BE-IGNORED",
                "provenances": [
                    {
                        "campo_id": "ID-nombre_completo",
                        "valor_extraido": "Ana Lopez",
                        "pagina_origen": 1,
                        "confianza_extraccion": 0.9,
                        "estado_validacion": "extraido",
                    }
                ],
            }
        )
        self.assertEqual(parsed.curp, "LOAA800101MDFXXX09")
        self.assertFalse(hasattr(parsed, "rfc"))
        self.assertEqual(parsed.provenances[0].pagina_origen, "1")

    def test_comprobante_age_helper(self):
        from datetime import date, timedelta

        from api.compliance.document_extraction.agents import _older_than_three_months

        old = (date.today() - timedelta(days=100)).isoformat()
        recent = date.today().isoformat()
        self.assertTrue(_older_than_three_months(old))
        self.assertFalse(_older_than_three_months(recent))
        self.assertIsNone(_older_than_three_months(None))

    @patch("api.compliance.tasks.extract_pld_expedient_document.delay")
    def test_upload_sets_pending_and_enqueues(self, delay):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from api.compliance.models import PLDExpedientDocument

        response = self.client.post(
            f"/v1/compliance/my-expedients/{self.entity.id}/documents/",
            {
                "slot_key": "acta_constitutiva",
                "file": SimpleUploadedFile(
                    "acta.pdf", b"%PDF-1.4", content_type="application/pdf"
                ),
            },
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(response.status_code, 200)
        slot = next(
            item
            for item in response.json()["document_slots"]
            if item["slot_key"] == "acta_constitutiva"
        )
        self.assertEqual(slot["document"]["extraction_status"], "pending")
        self.assertEqual(slot["document"]["extracted_payload"], {})
        doc = PLDExpedientDocument.objects.get()
        delay.assert_called_once_with(str(doc.id), "en")

    def test_reset_expedient_wipes_and_keeps_row(self):
        from django.core.files.base import ContentFile
        from django.utils import timezone

        from api.compliance.models import (
            PLDClarificationRequest,
            PLDExpedient,
            PLDExpedientDocument,
            PLDExpedientStatus,
        )
        from api.esign.models import SignatureRequest

        self.entity.metadata = {
            "legal_name": "ACME SA",
            "controllers": [{"name": "Ana Lopez"}],
        }
        self.entity.save(update_fields=["metadata", "updated_at"])
        doc = PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="acta_constitutiva",
            document_kind="acta_constitutiva",
            original_filename="acta.pdf",
            content_type="application/pdf",
            file_size=8,
        )
        doc.file.save("acta.pdf", ContentFile(b"%PDF-1.4"), save=True)
        PLDClarificationRequest.objects.create(
            expedient=self.expedient,
            stage=PLDClarificationRequest.Stage.IDENTIFICATION,
            prompt="Confirma el RFC",
        )
        sr = SignatureRequest.objects.create(
            organization=self.org,
            requested_by=self.owner,
            document_kind="kyc_file",
            title="Expediente",
            signatory_name="ACME SA",
            signatory_email="extract@example.com",
            source_file=None,
        )
        self.expedient.status = PLDExpedientStatus.WAITING_SIGN
        self.expedient.prequalification_status = (
            PLDExpedient.PrequalificationStatus.SUCCEEDED
        )
        self.expedient.prequalification_payload = {"verdict": "ready_for_list_screening"}
        self.expedient.prequalified_at = timezone.now()
        self.expedient.screening_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
        self.expedient.screening_payload = {"verdict": "clear"}
        self.expedient.screened_at = timezone.now()
        self.expedient.risk_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
        self.expedient.risk_payload = {"semaphore": "green"}
        self.expedient.risked_at = timezone.now()
        self.expedient.signature_request = sr
        self.expedient.packet_file.save(
            "packet.pdf", ContentFile(b"%PDF-1.4"), save=False
        )
        self.expedient.save()
        expedient_id = self.expedient.id
        response = self.client.patch(
            f"/v1/compliance/my-expedients/{self.entity.id}/",
            {"action": "reset_expedient"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["id"], str(self.entity.id))
        self.assertEqual(body["expedient"]["id"], str(expedient_id))
        self.assertEqual(body["expedient"]["status"], "data_collection")
        self.assertEqual(body["metadata"], {})
        self.assertTrue(
            all(slot["document"] is None for slot in body["document_slots"])
        )
        self.assertEqual(body["clarification_requests"], [])
        self.entity.refresh_from_db()
        self.expedient.refresh_from_db()
        self.assertEqual(self.entity.metadata, {})
        self.assertEqual(self.expedient.status, PLDExpedientStatus.DATA_COLLECTION)
        self.assertEqual(self.expedient.prequalification_payload, {})
        self.assertEqual(self.expedient.screening_payload, {})
        self.assertEqual(self.expedient.risk_payload, {})
        self.assertIsNone(self.expedient.signature_request_id)
        self.assertFalse(self.expedient.packet_file)
        self.assertEqual(self.expedient.documents.count(), 0)
        self.assertEqual(self.expedient.clarification_requests.count(), 0)
        self.assertEqual(PLDExpedient.objects.filter(entity=self.entity).count(), 1)
        self.assertTrue(SignatureRequest.objects.filter(pk=sr.pk).exists())

    @patch("api.ai_layers.agent_loop.AgentLoop.create")
    def test_task_writes_acta_shareholders(self, create_loop):
        from django.core.files.base import ContentFile

        from api.ai_layers.agent_loop import AgentLoopResult
        from api.compliance.document_extraction.schemas import (
            ActaConstitutivaExtraction,
            ShareholderExtraction,
        )
        from api.compliance.models import PLDExpedientDocument
        from api.compliance.tasks import extract_pld_expedient_document

        doc = PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="acta_constitutiva",
            document_kind="acta_constitutiva",
            original_filename="acta.pdf",
            content_type="application/pdf",
            file_size=8,
            extraction_status=PLDExpedientDocument.ExtractionStatus.PENDING,
        )
        doc.file.save("acta.pdf", ContentFile(b"%PDF-1.4"), save=True)

        parsed = ActaConstitutivaExtraction(
            legal_name="ACME SA",
            shareholders=[
                ShareholderExtraction(
                    name="Ana Lopez",
                    ownership_percentage="55",
                ),
                ShareholderExtraction(
                    name="Luis Perez",
                    ownership_percentage="5",
                ),
            ],
            controllers=[
                {
                    "name": "Ana Lopez",
                    "ownership_percentage": "55",
                    "reason": "Owns 55% of the shares",
                },
                {
                    "name": "Luis Perez",
                    "ownership_percentage": "5",
                    "reason": "Can veto changes to the bylaws",
                    "needs_clarification": True,
                },
            ],
            ownership_may_be_stale=True,
        )
        loop = create_loop.return_value
        loop.run.return_value = AgentLoopResult(
            output=parsed,
            messages=[],
            iterations=1,
            usage={
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
        )

        extract_pld_expedient_document(str(doc.id))
        doc.refresh_from_db()
        self.assertEqual(
            doc.extraction_status,
            PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
        )
        self.assertEqual(doc.extracted_payload.get("legal_name"), "ACME SA")
        self.assertEqual(
            doc.extracted_payload["shareholders"][0]["ownership_percentage"],
            "55",
        )
        self.entity.refresh_from_db()
        reasons = {
            row["name"]: row.get("reason")
            for row in self.entity.metadata.get("controllers", [])
        }
        self.assertEqual(reasons["Ana Lopez"], "Owns 55% of the shares")
        self.assertEqual(reasons["Luis Perez"], "Can veto changes to the bylaws")
        create_loop.assert_called_once()
        kwargs = create_loop.call_args.kwargs
        self.assertEqual(kwargs["model"], "gpt-6-luna")
        self.assertEqual(kwargs["repair_model"], "gpt-6-luna")
        self.assertEqual(kwargs["reasoning_effort"], "high")
        self.assertEqual(kwargs["tools"][0]["name"], "fill_form_variable")
        self.assertEqual(kwargs["max_iterations"], 8)
        self.assertIn("English", kwargs["instructions"])
        run_payload = loop.run.call_args[0][0]
        content = run_payload[0]["content"]
        self.assertEqual(content[0]["type"], "input_text")
        self.assertEqual(content[1]["type"], "input_file")
        self.assertIn("file_data", content[1])
        self.assertEqual(doc.extracted_payload["_meta"]["document_id"], str(doc.id))
        self.assertEqual(
            doc.extracted_payload["_meta"]["nombre_archivo"], "acta.pdf"
        )

    def test_control_clause_controller_requires_clarification(self):
        from api.compliance.models import PLDExpedientDocument
        from api.compliance.prequalification.deterministic import (
            control_clause_request_specs,
        )

        PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="acta_constitutiva",
            document_kind="acta_constitutiva",
            original_filename="acta.pdf",
            extracted_payload={
                "controllers": [
                    {
                        "name": "Ana Lopez",
                        "ownership_percentage": "55",
                        "reason": "Tiene el 55% de las acciones",
                        "needs_clarification": False,
                    },
                    {
                        "name": "Luis Perez",
                        "ownership_percentage": "5",
                        "reason": "Puede vetar cambios a los estatutos",
                        "needs_clarification": True,
                    },
                ]
            },
        )
        specs = control_clause_request_specs(self.entity)
        self.assertEqual(len(specs), 1)
        self.assertIn("Luis Perez", specs[0].prompt)
        self.assertIn("Puede vetar cambios a los estatutos", specs[0].prompt)
        self.assertEqual(specs[0].target, "controllers")

    def test_spec_identification_schemas_cover_campo_ids(self):
        from api.compliance.document_extraction.schemas import schema_for_kind
        from api.compliance.document_extraction.spec_fields import (
            SPEC_FIELDS_BY_KIND,
            missing_spec_fields,
        )

        for kind, mapping in SPEC_FIELDS_BY_KIND.items():
            schema = schema_for_kind(kind)
            fields = schema.model_fields
            for path in mapping.values():
                root = path.split(".", 1)[0]
                self.assertIn(root, fields, f"{kind} missing {root} for {path}")
        empty = missing_spec_fields("constancia_fiscal", {})
        self.assertIn("CSF-rfc", empty)
        self.assertIn("CSF-fecha_inicio_operaciones", empty)
        filled = missing_spec_fields(
            "official_id",
            {
                "document_subtype": "ine",
                "full_name": "Ana",
                "date_of_birth": "1980-01-01",
                "nationality": "MX",
                "sex": "M",
                "address_text": "Calle 1",
                "document_number": "ABC",
                "issue_date": "2018-01-01",
                "expiry_date": "2028-01-01",
            },
        )
        self.assertEqual(filled, [])
        cfdi = schema_for_kind("cfdi")
        self.assertIn("uuid", cfdi.model_fields)
        self.assertIn("provenances", schema_for_kind("acta_constitutiva").model_fields)
        self.assertIn("summary", schema_for_kind("acta_constitutiva").model_fields)
        self.assertIn("summary", schema_for_kind("official_id").model_fields)

    @patch("api.compliance.tasks.screen_pld_expedient.delay")
    @patch("api.compliance.tasks.extract_pld_expedient_document.delay")
    def test_confirm_documents_requires_succeeded_extraction(self, delay, screen_delay):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from api.compliance.models import PLDExpedientDocument

        too_soon = self.client.patch(
            f"/v1/compliance/my-expedients/{self.entity.id}/",
            {"action": "confirm_documents"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(too_soon.status_code, 400)
        self.assertEqual(too_soon.json()["error"], "missing-documents")

        for slot_key, kind in (
            ("acta_constitutiva", "acta_constitutiva"),
            ("constancia_fiscal", "constancia_fiscal"),
            ("comprobante_domicilio", "comprobante_domicilio"),
            ("id_representante", "id_representante"),
            ("curp_representante", "curp_representante"),
            ("cfdi", "cfdi"),
            ("id_controlador:0", "id_controlador"),
        ):
            uploaded = self.client.post(
                f"/v1/compliance/my-expedients/{self.entity.id}/documents/",
                {
                    "slot_key": slot_key,
                    "file": SimpleUploadedFile(
                        f"{slot_key}.pdf", b"%PDF-1.4", content_type="application/pdf"
                    ),
                },
                HTTP_AUTHORIZATION=f"Token {self.token.key}",
            )
            self.assertEqual(uploaded.status_code, 200)

        pending = self.client.patch(
            f"/v1/compliance/my-expedients/{self.entity.id}/",
            {"action": "confirm_documents"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(pending.status_code, 400)
        self.assertEqual(pending.json()["error"], "extraction-pending")

        PLDExpedientDocument.objects.filter(expedient=self.expedient).update(
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
            extracted_payload={"ok": True},
        )
        still_pending = self.client.patch(
            f"/v1/compliance/my-expedients/{self.entity.id}/",
            {"action": "confirm_documents"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(still_pending.status_code, 400)
        self.assertEqual(still_pending.json()["error"], "prequalification-pending")

        from api.compliance.models import PLDExpedient

        PLDExpedient.objects.filter(pk=self.expedient.pk).update(
            prequalification_status=PLDExpedient.PrequalificationStatus.SUCCEEDED,
            prequalification_payload={
                "verdict": "ready_for_list_screening",
                "summary": "ok",
                "findings": [],
            },
        )
        from api.compliance.clarifications import InviteeRequestSpec, replace_open_requests
        from api.compliance.models import PLDClarificationRequest

        replace_open_requests(
            self.expedient,
            PLDClarificationRequest.Stage.IDENTIFICATION,
            [
                InviteeRequestSpec(
                    prompt="Escribe el RFC correcto.",
                    answer_type="text",
                    target="rfc",
                )
            ],
        )
        blocked = self.client.patch(
            f"/v1/compliance/my-expedients/{self.entity.id}/",
            {"action": "confirm_documents"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(blocked.json()["error"], "clarification-pending")
        PLDClarificationRequest.objects.filter(expedient=self.expedient).update(
            status=PLDClarificationRequest.Status.CANCELLED
        )
        confirmed = self.client.patch(
            f"/v1/compliance/my-expedients/{self.entity.id}/",
            {"action": "confirm_documents", "truthfulness_accepted": True},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(
            confirmed.json()["expedient"]["status"], "cross_reference"
        )
        screen_delay.assert_called_once()

    def test_deterministic_rfc_mismatch_blocks(self):
        from api.compliance.models import PLDExpedientDocument
        from api.compliance.prequalification.deterministic import (
            deterministic_findings,
            verdict_from_findings,
        )

        self.entity.metadata = {
            **self.entity.metadata,
            "rfc": "AAA010101AAA",
        }
        self.entity.save(update_fields=["metadata", "updated_at"])
        PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="constancia_fiscal",
            document_kind="constancia_fiscal",
            original_filename="csf.pdf",
            extracted_payload={"rfc": "BBB010101BBB"},
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
        )
        findings = deterministic_findings(self.entity)
        codes = {item.code for item in findings}
        self.assertIn("rfc_mismatch", codes)
        self.assertEqual(verdict_from_findings(findings), "blocked")

    def test_deterministic_controller_missing_and_legal_name(self):
        from api.compliance.models import PLDExpedientDocument
        from api.compliance.prequalification.deterministic import (
            deterministic_findings,
        )

        self.entity.metadata = {
            **self.entity.metadata,
            "legal_name": "ACME SA",
            "controllers": [],
            "is_own_controller": False,
        }
        self.entity.save(update_fields=["metadata", "updated_at"])
        PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="constancia_fiscal",
            document_kind="constancia_fiscal",
            original_filename="csf.pdf",
            extracted_payload={
                "rfc": "AAA010101AAA",
                "legal_name_or_full_name": "OTRA SA",
            },
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
        )
        codes = {item.code for item in deterministic_findings(self.entity)}
        self.assertIn("legal_name_mismatch", codes)
        self.assertIn("controller_missing", codes)

    def test_legal_name_ignores_entity_suffix_variants(self):
        from api.compliance.models import PLDExpedientDocument
        from api.compliance.prequalification.deterministic import (
            deterministic_findings,
        )

        self.entity.metadata = {
            **self.entity.metadata,
            "legal_name": "Construcciones Ruble sa de cv",
        }
        self.entity.save(update_fields=["metadata", "updated_at"])
        PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="constancia_fiscal",
            document_kind="constancia_fiscal",
            original_filename="csf.pdf",
            extracted_payload={
                "rfc": "CRU200430SBA",
                "legal_name_or_full_name": "CONSTRUCCIONES RUBLE",
            },
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
        )
        PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="acta_constitutiva",
            document_kind="acta_constitutiva",
            original_filename="acta.pdf",
            extracted_payload={
                "legal_name": "CONSTRUCCIONES RUBLE, SOCIEDAD ANONIMA DE CAPITAL VARIABLE",
            },
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
        )
        codes = {item.code for item in deterministic_findings(self.entity)}
        self.assertNotIn("legal_name_mismatch", codes)
        missing = [
            item
            for item in deterministic_findings(self.entity)
            if item.code == "extraction_fields_missing"
            and item.target == "acta_constitutiva"
        ]
        evidence = missing[0].evidence if missing else ""
        self.assertNotIn("ACTA-rfc", evidence)
        self.assertNotIn("ACTA-folio_mercantil", evidence)
        self.assertNotIn("ACTA-objeto_social", evidence)

    @patch("api.ai_layers.agent_loop.AgentLoop.create")
    def test_prequalify_task_persists_verdict(self, create_loop):
        from api.ai_layers.agent_loop import AgentLoopResult
        from api.compliance.models import PLDExpedient, PLDExpedientDocument
        from api.compliance.prequalification.schemas import PrequalificationResult
        from api.compliance.tasks import prequalify_pld_expedient

        self.entity.metadata = {
            "legal_name": "ACME SA",
            "constitution_date": "2020-01-15",
            "rfc": "AAA010101AAA",
            "economic_activity": "Comercio",
            "address": {
                "country": "MX",
                "postal_code": "01000",
                "state": "Ciudad de Mexico",
                "municipality": "Alvaro Obregon",
                "city": "CDMX",
                "neighborhood": "San Angel",
                "street": "Revolucion",
                "exterior_number": "1",
            },
            "representative": {
                "given_names": "Ana",
                "surnames": "Lopez",
                "identification": {
                    "document_type": "ine",
                    "document_number": "123",
                },
            },
            "controllers": [{"name": "Ana Lopez", "email": "ana@example.com"}],
        }
        self.entity.save(update_fields=["metadata", "updated_at"])

        for slot_key, kind in (
            ("acta_constitutiva", "acta_constitutiva"),
            ("constancia_fiscal", "constancia_fiscal"),
            ("comprobante_domicilio", "comprobante_domicilio"),
            ("id_representante", "id_representante"),
            ("curp_representante", "curp_representante"),
            ("cfdi", "cfdi"),
            ("id_controlador:0", "id_controlador"),
        ):
            PLDExpedientDocument.objects.create(
                expedient=self.expedient,
                slot_key=slot_key,
                document_kind=kind,
                original_filename=f"{slot_key}.pdf",
                extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
                extracted_payload={"ok": True},
            )
        parsed = PrequalificationResult(
            ruleset_version="2026.1",
            verdict="needs_review",
            summary="Observaciones menores",
            findings=[],
            controllers=["Ana Lopez"],
        )
        loop = create_loop.return_value
        loop.run.return_value = AgentLoopResult(
            output=parsed,
            messages=[],
            iterations=1,
            usage={
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
        )
        prequalify_pld_expedient(str(self.expedient.id))
        self.expedient.refresh_from_db()
        self.assertEqual(
            self.expedient.prequalification_status,
            PLDExpedient.PrequalificationStatus.SUCCEEDED,
        )
        self.assertEqual(
            self.expedient.prequalification_payload.get("verdict"),
            "needs_review",
        )

    @patch("api.ai_layers.agent_loop.AgentLoop.create")
    def test_prequalify_keeps_only_model_findings(self, create_loop):
        from api.ai_layers.agent_loop import AgentLoopResult
        from api.compliance.models import PLDExpedient, PLDExpedientDocument
        from api.compliance.prequalification.schemas import PrequalificationResult
        from api.compliance.tasks import prequalify_pld_expedient

        self.entity.metadata = {
            **self.entity.metadata,
            "legal_name": "ACME SA",
            "rfc": "AAA010101AAA",
        }
        self.entity.save(update_fields=["metadata", "updated_at"])
        PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="constancia_fiscal",
            document_kind="constancia_fiscal",
            original_filename="csf.pdf",
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
            extracted_payload={"rfc": "BBB010101BBB", "legal_name_or_full_name": "OTRA SA"},
        )
        for slot_key, kind in (
            ("acta_constitutiva", "acta_constitutiva"),
            ("comprobante_domicilio", "comprobante_domicilio"),
            ("id_representante", "id_representante"),
            ("curp_representante", "curp_representante"),
            ("cfdi", "cfdi"),
            ("id_controlador:0", "id_controlador"),
        ):
            PLDExpedientDocument.objects.create(
                expedient=self.expedient,
                slot_key=slot_key,
                document_kind=kind,
                original_filename=f"{slot_key}.pdf",
                extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
                extracted_payload={"ok": True},
            )
        parsed = PrequalificationResult(
            ruleset_version="2026.1",
            verdict="ready_for_list_screening",
            summary="Listo",
            findings=[],
            controllers=["Ana Lopez"],
        )
        loop = create_loop.return_value
        loop.run.return_value = AgentLoopResult(
            output=parsed,
            messages=[],
            iterations=1,
            usage={
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
        )
        prequalify_pld_expedient(str(self.expedient.id))
        self.expedient.refresh_from_db()
        self.assertEqual(
            self.expedient.prequalification_payload.get("verdict"),
            "ready_for_list_screening",
        )
        self.assertEqual(self.expedient.prequalification_payload.get("findings"), [])

    @patch("api.compliance.tasks.prequalify_pld_expedient.delay")
    def test_rerun_prequalification_runs_once(self, delay):
        from api.compliance.models import PLDExpedient, PLDExpedientDocument

        self.expedient.prequalification_status = (
            PLDExpedient.PrequalificationStatus.SUCCEEDED
        )
        self.expedient.save(update_fields=["prequalification_status", "updated_at"])
        for slot_key, kind in (
            ("acta_constitutiva", "acta_constitutiva"),
            ("constancia_fiscal", "constancia_fiscal"),
            ("comprobante_domicilio", "comprobante_domicilio"),
            ("id_representante", "id_representante"),
            ("curp_representante", "curp_representante"),
            ("cfdi", "cfdi"),
            ("id_controlador:0", "id_controlador"),
        ):
            PLDExpedientDocument.objects.create(
                expedient=self.expedient,
                slot_key=slot_key,
                document_kind=kind,
                original_filename=f"{slot_key}.pdf",
                extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
                extracted_payload={"ok": True},
            )
        response = self.client.patch(
            f"/v1/compliance/my-expedients/{self.entity.id}/",
            {"action": "rerun_prequalification"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["expedient"]["prequalification_status"], "succeeded"
        )
        delay.assert_not_called()

    def test_invitee_payload_hides_findings_and_blocks_open_requests(self):
        from api.compliance.clarifications import InviteeRequestSpec, replace_open_requests
        from api.compliance.models import PLDClarificationRequest, PLDExpedient

        PLDExpedient.objects.filter(pk=self.expedient.pk).update(
            prequalification_status=PLDExpedient.PrequalificationStatus.SUCCEEDED,
            prequalification_payload={
                "verdict": "needs_review",
                "summary": "confirma el RFC",
                "findings": [{"code": "rfc_mismatch", "severity": "blocker", "summary": "secret"}],
                "human_notes": "internal",
            },
            screening_status=PLDExpedient.PrequalificationStatus.SUCCEEDED,
            screening_payload={
                "verdict": "escalate",
                "summary": "Tu expediente sigue en revision interna.",
                "hits": [{"list_slug": "onu_csnu", "primary_name": "secret"}],
            },
        )
        replace_open_requests(
            self.expedient,
            PLDClarificationRequest.Stage.IDENTIFICATION,
            [
                InviteeRequestSpec(
                    prompt="Escribe el RFC correcto.",
                    answer_type="text",
                    target="rfc",
                )
            ],
        )
        listed = self.client.get(
            "/v1/compliance/my-expedients/",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(listed.status_code, 200)
        row = listed.json()["results"][0]
        self.assertEqual(row["expedient"]["prequalification"]["summary"], "confirma el RFC")
        self.assertEqual(
            row["expedient"]["prequalification"]["debug"]["findings"],
            [
                {
                    "code": "rfc_mismatch",
                    "severity": "blocker",
                    "target": "",
                    "summary": "secret",
                    "evidence": "",
                    "source_ids": [],
                }
            ],
        )
        self.assertNotIn("human_notes", row["expedient"]["prequalification"])
        self.assertNotIn("findings", row["expedient"]["prequalification"])
        self.assertEqual(
            row["expedient"]["screening"]["summary"],
            "Tu expediente sigue en revision interna.",
        )
        self.assertNotIn("hits", row["expedient"]["screening"])
        self.assertNotIn("verdict", row["expedient"]["screening"])
        self.assertEqual(len(row["clarification_requests"]), 1)

    @patch("api.ai_layers.agent_loop.AgentLoop.create")
    def test_validation_is_pending_before_review_flag_clears(self, create_loop):
        from api.ai_layers.agent_loop import AgentLoopResult
        from api.compliance.clarifications import set_text_review
        from api.compliance.models import PLDClarificationRequest, PLDExpedient
        from api.compliance.prequalification.agents import settle_clarification_answers
        from api.compliance.prequalification.agents import ClarificationSettleResult
        from api.compliance.prequalification.agents import ClarificationTextCheck

        self.expedient.prequalification_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
        self.expedient.save(update_fields=["prequalification_status", "updated_at"])
        item = PLDClarificationRequest.objects.create(
            expedient=self.expedient,
            stage=PLDClarificationRequest.Stage.IDENTIFICATION,
            prompt="Quien controla?",
            answer_type=PLDClarificationRequest.AnswerType.TEXT,
            text_answer="Blanca Lilia",
        )
        set_text_review(self.expedient, item.id, "reviewing")
        seen = {}
        real = set_text_review

        def spy(expedient, request_id, state):
            if state is None:
                expedient.refresh_from_db()
                seen["prequalification_status"] = expedient.prequalification_status
            return real(expedient, request_id, state)

        loop = create_loop.return_value
        loop.run.return_value = AgentLoopResult(
            output=ClarificationSettleResult(
                checks=[ClarificationTextCheck(request_id=str(item.id), satisfies=True)]
            ),
            messages=[],
            iterations=1,
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )
        with patch(
            "api.compliance.clarifications.set_text_review",
            side_effect=spy,
        ):
            settle_clarification_answers(self.expedient)
        self.assertEqual(
            seen["prequalification_status"],
            PLDExpedient.PrequalificationStatus.PENDING,
        )

    def test_answer_clarification_text_updates_rfc(self):
        from api.compliance.clarifications import InviteeRequestSpec, replace_open_requests
        from api.compliance.models import PLDClarificationRequest

        created = replace_open_requests(
            self.expedient,
            PLDClarificationRequest.Stage.IDENTIFICATION,
            [
                InviteeRequestSpec(
                    prompt="Escribe el RFC correcto.",
                    answer_type="text",
                    target="rfc",
                )
            ],
        )
        request_id = str(created[0].id)
        with patch("api.compliance.tasks.settle_pld_clarifications.delay") as settle:
            answered = self.client.patch(
                f"/v1/compliance/my-expedients/{self.entity.id}/",
                {
                    "action": "answer_clarification",
                    "request_id": request_id,
                    "text": "AAA010101AAA",
                },
                format="json",
                HTTP_AUTHORIZATION=f"Token {self.token.key}",
            )
        self.assertEqual(answered.status_code, 200)
        created[0].refresh_from_db()
        self.assertEqual(created[0].status, PLDClarificationRequest.Status.OPEN)
        self.assertEqual(created[0].text_answer, "AAA010101AAA")
        self.assertEqual(answered.json()["clarification_requests"][0]["text_review"], "reviewing")
        settle.assert_called_once()

    def test_identification_packet_pdf_lists_entity_and_docs(self):
        import fitz

        from api.compliance.models import PLDExpedientDocument
        from api.compliance.packet.pdf import build_identification_packet_pdf

        PLDExpedientDocument.objects.create(
            expedient=self.expedient,
            slot_key="constancia_fiscal",
            document_kind="constancia_fiscal",
            original_filename="csf.pdf",
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
        )
        pdf_bytes = build_identification_packet_pdf(self.entity)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        opened = fitz.open(stream=pdf_bytes, filetype="pdf")
        text = "".join(page.get_text() for page in opened)
        opened.close()
        self.assertIn("ACME SA", text)
        self.assertIn("csf.pdf", text)
        self.assertIn("PLD Extract Org", text)

    @patch("api.esign.tasks.submit_signature_request_to_jaak.delay")
    def test_clear_screening_dispatches_packet_for_signature(self, delay):
        from api.compliance.models import PLDExpedient, PLDExpedientStatus
        from api.compliance.packet import maybe_dispatch_identification_packet
        from api.esign.models import SignatureRequest, SignatureSigner

        self.entity.metadata = {
            **self.entity.metadata,
            "representative": {
                "given_names": "Ana",
                "surnames": "Lopez",
            },
            "controllers": [
                {"name": "Ana Lopez", "email": "extract@example.com"},
                {"name": "Luis Perez", "email": "luis@bc.com"},
            ],
        }
        self.entity.save(update_fields=["metadata", "updated_at"])

        PLDExpedient.objects.filter(pk=self.expedient.pk).update(
            status=PLDExpedientStatus.CROSS_REFERENCE,
            screening_status=PLDExpedient.PrequalificationStatus.SUCCEEDED,
            screening_payload={"verdict": "escalate", "summary": "internal"},
        )
        self.expedient.refresh_from_db()
        maybe_dispatch_identification_packet(self.expedient)
        self.assertFalse(SignatureRequest.objects.exists())

        PLDExpedient.objects.filter(pk=self.expedient.pk).update(
            screening_payload={"verdict": "clear", "summary": "en revision"},
            risk_payload={"semaphore": "orange", "ready_for_signature": False},
        )
        self.expedient.refresh_from_db()
        maybe_dispatch_identification_packet(self.expedient)
        self.assertFalse(SignatureRequest.objects.exists())

        PLDExpedient.objects.filter(pk=self.expedient.pk).update(
            risk_payload={"semaphore": "green", "ready_for_signature": True}
        )
        self.expedient.refresh_from_db()
        maybe_dispatch_identification_packet(self.expedient)
        self.expedient.refresh_from_db()
        self.assertEqual(self.expedient.status, PLDExpedientStatus.WAITING_SIGN)
        self.assertTrue(self.expedient.packet_file)
        sr = SignatureRequest.objects.get()
        self.assertEqual(sr.provider, "jaak")
        self.assertEqual(sr.signatory_name, "ACME SA")
        self.assertEqual(sr.signatory_email, "extract@example.com")
        self.assertEqual(sr.document_kind, "kyc_file")
        self.assertEqual(sr.signers.count(), 1)
        self.assertTrue(
            sr.signers.filter(
                email="extract@example.com", role=SignatureSigner.Role.COMPANY
            ).exists()
        )
        delay.assert_called_once_with(str(sr.id))

        listed = self.client.get(
            "/v1/compliance/my-expedients/",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        row = listed.json()["results"][0]
        self.assertEqual(row["expedient"]["signing"]["signer_count"], 1)
        self.assertEqual(row["expedient"]["signing"]["email"], "extract@example.com")
        self.assertTrue(row["expedient"]["packet_ready"])
        self.assertNotIn("hits", row["expedient"]["screening"])
        self.assertNotIn("verdict", row["expedient"]["screening"])
        self.assertNotIn("reasons", row["expedient"]["screening"])
        self.assertNotIn("list_slug", str(row["expedient"]["screening"]))
        packet = self.client.get(
            f"/v1/compliance/my-expedients/{self.entity.id}/packet/",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(packet.status_code, 200)
        self.assertEqual(packet["Content-Type"], "application/pdf")

    def test_invitee_packet_download_missing_is_404(self):
        missing = self.client.get(
            f"/v1/compliance/my-expedients/{self.entity.id}/packet/",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(missing.status_code, 404)

    def test_pld_signature_webhook_stores_packet_and_delivers(self):
        from unittest.mock import patch

        from api.compliance.models import PLDExpedientStatus
        from api.esign.models import SignatureRequest, SignatureRequestStatus
        from api.esign.tasks import process_mifiel_webhook_event

        sr = SignatureRequest.objects.create(
            organization=self.org,
            requested_by=self.owner,
            document_kind="kyc_file",
            title="Expediente",
            signatory_name="ACME SA",
            signatory_email="extract@example.com",
            source_file=None,
            provider_document_id="mifiel-pld-1",
        )
        self.expedient.signature_request = sr
        self.expedient.status = PLDExpedientStatus.WAITING_SIGN
        self.expedient.save(
            update_fields=["signature_request", "status", "updated_at"]
        )
        with patch("api.esign.tasks.MifielClient") as mock_client_cls:
            mock_client_cls.return_value.download_signed_file.side_effect = [
                b"%PDF signed",
                b"<xml>signed</xml>",
            ]
            process_mifiel_webhook_event(
                payload={
                    "event": "document_closed",
                    "data": {
                        "external_id": str(sr.external_id),
                        "file_file_name": "expediente",
                    },
                }
            )
        sr.refresh_from_db()
        self.expedient.refresh_from_db()
        self.assertEqual(sr.status, SignatureRequestStatus.SIGNED)
        self.assertEqual(self.expedient.status, PLDExpedientStatus.DELIVERED)
        self.assertTrue(self.expedient.signed_packet)


class PLDInviteEmailTests(SimpleTestCase):
    def test_checklist_differs_by_person_type(self):
        from api.compliance.invites import pld_invite_prep_checklist

        fisica = pld_invite_prep_checklist("persona_fisica")
        moral = pld_invite_prep_checklist("persona_moral")
        self.assertTrue(any("CURP" in item for item in fisica["data"]))
        self.assertTrue(any("INE" in item for item in fisica["documents_now"]))
        self.assertTrue(any("CFDI" in item for item in fisica["documents_now"]))
        self.assertTrue(
            any("acta constitutiva" in item.lower() for item in moral["documents_now"])
        )
        self.assertTrue(any("CURP del representante" in item for item in moral["documents_now"]))
        self.assertTrue(any("Excel" in item for item in moral["documents_later"]))

    @patch("api.compliance.invites.EmailService")
    def test_invite_email_body_includes_prep_lists(self, service_cls):
        from api.compliance.invites import send_pld_invite_email

        send_pld_invite_email(
            invite_email="ana@example.com",
            organization_name="Acme",
            signup_url="https://app.example/signup?pld_invite=tok",
            person_type="persona_moral",
        )
        html = service_cls.return_value.send_email.call_args.kwargs["html"]
        self.assertIn("Datos a tener listos", html)
        self.assertIn("Acta constitutiva", html)
        self.assertIn("Se pueden cargar despues", html)
        self.assertIn("Excel", html)
        self.assertIn("Completar expediente", html)


class PublicExtractionErrorTests(SimpleTestCase):
    def test_maps_known_messages_to_stable_codes(self):
        from api.compliance.document_extraction.errors import public_extraction_error

        self.assertEqual(public_extraction_error(ValueError("File is empty")), "file-empty")
        self.assertEqual(
            public_extraction_error(ValueError("File content not available")),
            "file-unavailable",
        )
        self.assertEqual(
            public_extraction_error(ValueError("Extractor did not return structured output")),
            "no-structured-output",
        )
        self.assertEqual(
            public_extraction_error(ValueError("Failed to analyze document: boom")),
            "unreadable",
        )
        self.assertEqual(public_extraction_error(RuntimeError("timeout")), "extraction-failed")
        self.assertEqual(
            public_extraction_error(ValueError("The file cannot be reopened.")),
            "file-unavailable",
        )


class ExtractionHydrateTests(SimpleTestCase):
    def test_fills_acta_fields_from_sociedad_provenances(self):
        from api.compliance.document_extraction.hydrate import hydrate_extraction
        from api.compliance.document_extraction.schemas import ActaConstitutivaExtraction

        empty = ActaConstitutivaExtraction.model_validate(
            {
                "provenances": [
                    {
                        "campo_id": "sociedad.razon_social",
                        "texto_origen": "The Ai Labs, S.A. de C.V.",
                        "estado_validacion": "extraido",
                    },
                    {
                        "campo_id": "sociedad.rfc",
                        "texto_origen": "RFC de la Persona Moral 123123123",
                        "estado_validacion": "extraido",
                    },
                    {
                        "campo_id": "sociedad.domicilio_social",
                        "texto_origen": "Calle 123 Centro CDMX",
                        "estado_validacion": "extraido",
                    },
                    {
                        "campo_id": "sociedad.capital_social.monto",
                        "texto_origen": "sin monto",
                        "estado_validacion": "no_encontrado",
                    },
                ]
            }
        )
        filled = hydrate_extraction(empty, "acta_constitutiva")
        self.assertEqual(filled.legal_name, "The Ai Labs, S.A. de C.V.")
        self.assertEqual(filled.rfc, "RFC de la Persona Moral 123123123")
        self.assertEqual(filled.registered_address.raw_text, "Calle 123 Centro CDMX")
        self.assertIsNone(filled.share_capital_amount)

    def test_fills_comprobante_fields_from_model_provenance_aliases(self):
        from api.compliance.document_extraction.hydrate import hydrate_extraction
        from api.compliance.document_extraction.schemas import (
            ComprobanteDomicilioExtraction,
        )

        empty = ComprobanteDomicilioExtraction.model_validate(
            {
                "issuer": "TELMEX",
                "provenances": [
                    {
                        "campo_id": "account_holder",
                        "valor_extraido": "CONSTRUCCIONES RUBLE",
                    },
                    {
                        "campo_id": "addresses",
                        "valor_extraido": "CARLOS PELLICER CAMARA 805, VILLAHERMOSA",
                    },
                    {
                        "campo_id": "dates",
                        "valor_extraido": "2026-09-02",
                    },
                    {
                        "campo_id": "dates.payment_due_date",
                        "valor_extraido": "2026-09-24",
                    },
                ],
            }
        )
        filled = hydrate_extraction(empty, "comprobante_domicilio")
        self.assertEqual(filled.account_holder_name, "CONSTRUCCIONES RUBLE")
        self.assertEqual(
            filled.service_address.raw_text,
            "CARLOS PELLICER CAMARA 805, VILLAHERMOSA",
        )
        self.assertEqual(filled.issue_or_period_date, "2026-09-02")

    def test_fills_official_id_fields_from_spanish_provenances(self):
        from api.compliance.document_extraction.hydrate import hydrate_extraction
        from api.compliance.document_extraction.schemas import OfficialIdExtraction

        empty = OfficialIdExtraction.model_validate(
            {
                "curp": "REBR831016MTCYQL04",
                "provenances": [
                    {
                        "campo_id": "tipo_identificacion",
                        "valor_extraido": "Credencial para votar (INE)",
                    },
                    {
                        "campo_id": "nombre_completo",
                        "valor_extraido": "BLANCA LILIA REYES RIQUE",
                    },
                    {
                        "campo_id": "fecha_nacimiento",
                        "valor_extraido": "1983-10-16",
                    },
                    {"campo_id": "sexo", "valor_extraido": "M"},
                    {
                        "campo_id": "clave_elector",
                        "valor_extraido": "RYQB83101627M000",
                    },
                    {"campo_id": "vigencia", "valor_extraido": "2028"},
                ],
            }
        )
        filled = hydrate_extraction(empty, "id_representante")
        self.assertEqual(filled.document_subtype, "ine")
        self.assertEqual(filled.full_name, "BLANCA LILIA REYES RIQUE")
        self.assertEqual(filled.date_of_birth, "1983-10-16")
        self.assertEqual(filled.sex, "M")
        self.assertEqual(filled.citizen_identifier, "RYQB83101627M000")
        self.assertEqual(filled.validity_year, "2028")
        self.assertIsNone(filled.curp)

    def test_official_id_uses_last_13_mrz_digits(self):
        from api.compliance.document_extraction.hydrate import hydrate_extraction
        from api.compliance.document_extraction.schemas import OfficialIdExtraction

        empty = OfficialIdExtraction.model_validate(
            {
                "document_number": "RYRQBL83101627M000",
                "provenances": [
                    {
                        "campo_id": "mrz",
                        "texto_origen": "IDMEX1726181815<<0485005767038",
                    }
                ],
            }
        )
        filled = hydrate_extraction(empty, "id_representante")
        self.assertEqual(filled.document_number, "0485005767038")
        self.assertEqual(filled.ocr, "0485005767038")
        self.assertEqual(filled.cic, "172618181")
        self.assertEqual(filled.citizen_identifier, "RYRQBL83101627M000")

    def test_fills_curp_fields_from_spanish_provenances(self):
        from api.compliance.document_extraction.hydrate import hydrate_extraction
        from api.compliance.document_extraction.schemas import CurpExtraction

        empty = CurpExtraction.model_validate(
            {
                "curp": "RERB831016MTCYQL04",
                "provenances": [
                    {
                        "campo_id": "nombre",
                        "valor_extraido": "BLANCA LILIA REYES RIQUE",
                    },
                    {
                        "campo_id": "entidad_registro",
                        "valor_extraido": "TABASCO",
                    },
                ],
            }
        )
        filled = hydrate_extraction(empty, "curp_representante")
        self.assertEqual(filled.full_name, "BLANCA LILIA REYES RIQUE")
        self.assertEqual(filled.entidad_nacimiento, "TABASCO")
        self.assertEqual(filled.curp, "RERB831016MTCYQL04")


class ExtractionInputTests(SimpleTestCase):
    def test_pdf_is_attached_as_input_file(self):
        from django.core.files.base import ContentFile

        from api.compliance.document_extraction.inspect_tool import extraction_user_content

        class _Doc:
            content_type = "application/pdf"
            original_filename = "acta.pdf"
            file = ContentFile(b"%PDF-1.4", name="acta.pdf")

        content = extraction_user_content(_Doc(), "Extract this")
        self.assertEqual(content[0]["type"], "input_text")
        self.assertEqual(content[1]["type"], "input_file")
        self.assertTrue(content[1]["file_data"].startswith("data:application/pdf;base64,"))

    def test_docx_is_sent_as_text_so_identifiers_can_be_replaced(self):
        from io import BytesIO

        from django.core.files.base import ContentFile
        from docx import Document

        from api.compliance.document_extraction.inspect_tool import extraction_user_content

        doc = Document()
        table = doc.add_table(rows=1, cols=1)
        table.cell(0, 0).text = "RFC GODE561231GR8"
        buf = BytesIO()
        doc.save(buf)

        class _Doc:
            content_type = (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            )
            original_filename = "factura.docx"
            file = ContentFile(buf.getvalue(), name="factura.docx")

        content = extraction_user_content(_Doc(), "Extract this")
        self.assertEqual([part["type"] for part in content], ["input_text", "input_text"])
        self.assertIn("GODE561231GR8", content[1]["text"])
        self.assertNotIn("file_data", content[1])




class OfficialIdExtractionSchemaTests(SimpleTestCase):
    def test_coerces_pagina_origen_int_to_str(self):
        from api.compliance.document_extraction.schemas import OfficialIdExtraction

        parsed = OfficialIdExtraction.model_validate(
            {
                "full_name": "Ana Lopez",
                "provenances": [
                    {
                        "campo_id": "ID-nombre_completo",
                        "valor_extraido": "Ana Lopez",
                        "pagina_origen": 1,
                    }
                ],
            }
        )
        self.assertEqual(parsed.provenances[0].pagina_origen, "1")

    def test_curp_schema_coerces_pagina_origen_int(self):
        from api.compliance.document_extraction.schemas import CurpExtraction

        parsed = CurpExtraction.model_validate(
            {
                "curp": "LOAA800101MDFXXX09",
                "provenances": [
                    {
                        "campo_id": "CURP-curp",
                        "valor_extraido": "LOAA800101MDFXXX09",
                        "pagina_origen": 1,
                    }
                ],
            }
        )
        self.assertEqual(parsed.provenances[0].pagina_origen, "1")

    def test_openai_schema_sets_additional_properties_false(self):
        from api.compliance.document_extraction.schemas import (
            CurpExtraction,
            OfficialIdExtraction,
        )
        from api.utils.openai_functions import _response_text_format_from_pydantic

        for model in (OfficialIdExtraction, CurpExtraction):
            fmt = _response_text_format_from_pydantic(model)
            schema = fmt["schema"]
            self.assertEqual(schema.get("additionalProperties"), False, model.__name__)
            self.assertNotIn("$ref", schema, model.__name__)


class RiskGateTests(SimpleTestCase):
    def _entity(self, **kwargs):
        from types import SimpleNamespace

        defaults = {
            "person_type": "persona_fisica",
            "metadata": {},
        }
        defaults.update(kwargs)
        return SimpleNamespace(**defaults)

    def _expedient(self, **kwargs):
        from types import SimpleNamespace

        defaults = {
            "prequalification_payload": {"findings": []},
            "screening_payload": {"verdict": "clear", "hits": []},
            "documents": [],
        }
        defaults.update(kwargs)
        return SimpleNamespace(**defaults)

    def test_rfc_mismatch_is_orange(self):
        from api.compliance.risk import evaluate_risk_gate

        result = evaluate_risk_gate(
            self._entity(),
            self._expedient(
                prequalification_payload={
                    "findings": [{"code": "rfc_mismatch"}]
                }
            ),
        )
        self.assertEqual(result.semaphore, "orange")
        self.assertFalse(result.ready_for_signature)
        self.assertIn("rfc_mismatch", result.reasons)

    def test_69b_definitivo_exact_is_red(self):
        from api.compliance.risk import evaluate_risk_gate

        result = evaluate_risk_gate(
            self._entity(),
            self._expedient(
                screening_payload={
                    "verdict": "escalate",
                    "hits": [
                        {
                            "list_slug": "sat_69b",
                            "reference_number": "1",
                            "primary_name": "ACME",
                            "strength": "exact",
                            "situation": "Definitivo",
                        }
                    ],
                }
            ),
        )
        self.assertEqual(result.semaphore, "red")
        self.assertEqual(result.fiscal_list_kind, "69b_definitivo")
        self.assertFalse(result.ready_for_signature)

    def test_69b_presunto_exact_is_orange_not_red(self):
        from api.compliance.risk import evaluate_risk_gate

        result = evaluate_risk_gate(
            self._entity(),
            self._expedient(
                screening_payload={
                    "verdict": "human_review",
                    "hits": [
                        {
                            "list_slug": "sat_69b",
                            "reference_number": "1",
                            "primary_name": "ACME",
                            "strength": "exact",
                            "situation": "Presunto",
                        }
                    ],
                }
            ),
        )
        self.assertEqual(result.semaphore, "orange")
        self.assertEqual(result.fiscal_list_kind, "69b_presunto")
        self.assertNotEqual(result.semaphore, "red")

    def test_clear_without_findings_is_green(self):
        from api.compliance.risk import evaluate_risk_gate

        result = evaluate_risk_gate(self._entity(), self._expedient())
        self.assertEqual(result.semaphore, "green")
        self.assertTrue(result.ready_for_signature)
        self.assertEqual(result.screening_class, "none")

    def test_org_list_hit_is_red(self):
        from api.compliance.risk import evaluate_risk_gate

        result = evaluate_risk_gate(
            self._entity(),
            self._expedient(
                screening_payload={
                    "verdict": "escalate",
                    "hits": [
                        {
                            "list_slug": "org_list:11111111-1111-1111-1111-111111111111",
                            "list_name": "Internos",
                            "reference_number": "AAA080808HL8",
                            "primary_name": "ACME",
                            "strength": "exact",
                        }
                    ],
                }
            ),
        )
        self.assertEqual(result.semaphore, "red")
        self.assertIn("org_list_hit", result.reasons)
        self.assertFalse(result.ready_for_signature)


class ScreeningRequestFilterTests(SimpleTestCase):
    def test_drops_ine_reconfirm_when_id_extracted(self):
        from types import SimpleNamespace

        from api.compliance.clarifications import InviteeRequestSpec
        from api.compliance.models import PLDExpedientDocument
        from api.compliance.screening.agents import _filter_screening_requests

        doc = SimpleNamespace(
            slot_key="id_representante",
            document_kind="id_representante",
            original_filename="ine.png",
            extraction_status=PLDExpedientDocument.ExtractionStatus.SUCCEEDED,
            extracted_payload={
                "document_number": "1726181815",
                "full_name": "BLANCA LILIA REYES RIQUE",
            },
        )
        exp = SimpleNamespace(documents=SimpleNamespace(all=lambda: [doc]))
        entity = SimpleNamespace(
            current_expedient=lambda: exp,
        )
        kept = _filter_screening_requests(
            entity,
            [
                InviteeRequestSpec(
                    prompt=(
                        "Confirme que el numero de identificacion INE 1726181815 "
                        "corresponde a Blanca Lilia Reyes Rique."
                    ),
                    answer_type="document",
                )
            ],
        )
        self.assertEqual(kept, [])


class FillFormVariableTests(TestCase):
    def setUp(self):
        from api.authenticate.models import UserProfile
        from api.compliance.models import PLDEntity, PLDPersonType, PLDRelationship

        _bootstrap()
        self.owner = User.objects.create_user(
            username="pld-fill-owner",
            email="pld-fill@test.com",
            password="x",
        )
        self.org = Organization.objects.create(
            name="PLD Fill Org",
            owner=self.owner,
            pld_access_enabled=True,
        )
        UserProfile.objects.update_or_create(
            user=self.owner,
            defaults={"organization": self.org},
        )
        self.entity = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=PLDRelationship.CLIENTE,
            user=self.owner,
            email="fill@example.com",
            metadata={"legal_name": "Typed SA"},
        )

    def test_writes_empty_and_corrects_mismatch(self):
        from api.compliance.document_extraction.fill_form_tool import (
            fill_form_variable_impl,
        )

        same = fill_form_variable_impl(self.entity, "legal_name", "Typed SA")
        self.assertFalse(same.filled)
        self.assertEqual(same.message, "unchanged")
        corrected = fill_form_variable_impl(self.entity, "legal_name", "From Acta SA")
        self.assertTrue(corrected.filled)
        written = fill_form_variable_impl(self.entity, "constitution_date", "2018-03-12")
        self.assertTrue(written.filled)
        country = fill_form_variable_impl(self.entity, "nationality", "mx")
        self.assertTrue(country.filled)
        unknown = fill_form_variable_impl(self.entity, "rfc_invented", "XAXX010101000")
        self.assertFalse(unknown.filled)
        blocked = fill_form_variable_impl(
            self.entity, "address.city", "Colima", scope="entity"
        )
        self.assertFalse(blocked.filled)
        self.assertEqual(blocked.message, "out of scope")
        self.entity.refresh_from_db()
        self.assertEqual(self.entity.metadata.get("legal_name"), "From Acta SA")
        self.assertEqual(self.entity.metadata.get("constitution_date"), "2018-03-12")
        self.assertEqual(self.entity.metadata.get("nationality"), "MX")

    def test_rejects_unknown_field_name(self):
        from api.compliance.document_extraction.fill_form_tool import (
            fill_form_variable_impl,
        )

        result = fill_form_variable_impl(self.entity, "javascript:alert", "x")
        self.assertFalse(result.filled)

    @patch("api.ai_layers.agent_loop.AgentLoop.create")
    def test_acta_extract_fills_empty_form_fields(self, create_loop):
        from django.core.files.base import ContentFile

        from api.ai_layers.agent_loop import AgentLoopResult
        from api.compliance.document_extraction.schemas import (
            ActaConstitutivaExtraction,
            AddressExtraction,
        )
        from api.compliance.models import PLDExpedient, PLDExpedientDocument
        from api.compliance.tasks import extract_pld_expedient_document

        self.entity.metadata = {}
        self.entity.save(update_fields=["metadata", "updated_at"])
        expedient = PLDExpedient.objects.create(
            organization=self.org,
            entity=self.entity,
        )
        doc = PLDExpedientDocument.objects.create(
            expedient=expedient,
            slot_key="acta_constitutiva",
            document_kind="acta_constitutiva",
            original_filename="acta.pdf",
            content_type="application/pdf",
            file_size=8,
            extraction_status=PLDExpedientDocument.ExtractionStatus.PENDING,
        )
        doc.file.save("acta.pdf", ContentFile(b"%PDF-1.4"), save=True)
        parsed = ActaConstitutivaExtraction(
            legal_name="Construcciones Ruble SA",
            constitution_date="2015-06-01",
            corporate_purpose="Construccion",
            registered_address=AddressExtraction(country="MX", city="Monterrey"),
        )
        loop = create_loop.return_value
        loop.run.return_value = AgentLoopResult(
            output=parsed,
            messages=[],
            iterations=1,
            usage={
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
        )
        extract_pld_expedient_document(str(doc.id), "es")
        self.entity.refresh_from_db()
        self.assertEqual(
            self.entity.metadata.get("legal_name"), "Construcciones Ruble SA"
        )
        self.assertEqual(self.entity.metadata.get("constitution_date"), "2015-06-01")
        self.assertEqual(self.entity.metadata.get("nationality"), "MX")
        self.assertEqual(self.entity.metadata.get("economic_activity"), "Construccion")
        self.assertEqual(self.entity.metadata.get("address", {}).get("city"), "Monterrey")
        self.assertEqual(create_loop.call_args.kwargs["tools"][0]["name"], "fill_form_variable")
        self.assertIn("Spanish", create_loop.call_args.kwargs["instructions"])


class ScreeningTargetTests(SimpleTestCase):
    def test_keeps_company_partners_controller_and_representative(self):
        from api.compliance.screening.agents import screening_targets

        class Docs:
            def all(self):
                return [
                    type(
                        "Doc",
                        (),
                        {
                            "document_kind": "constancia_fiscal",
                            "extracted_payload": {"rfc": "OTRO010101AAA"},
                        },
                    )(),
                    type(
                        "Doc",
                        (),
                        {
                            "document_kind": "acta_constitutiva",
                            "extracted_payload": {
                                "shareholders": [
                                    {"name": "Ana Lopez", "rfc": "LOPA800101AAA"}
                                ],
                                "administrators": [
                                    {
                                        "name": "Luis Perez",
                                        "role": "administrador_unico",
                                        "rfc": "PEPL800101AAA",
                                    }
                                ],
                            },
                        },
                    )(),
                ]

        class Expedients:
            def order_by(self, *_args):
                return self

            def first(self):
                return type("Exp", (), {"documents": Docs()})()

        entity = type(
            "Entity",
            (),
            {
                "metadata": {
                    "legal_name": "ACME",
                    "rfc": "ACM010101AAA",
                    "representative": {
                        "given_names": "Blanca",
                        "surnames": "Reyes",
                        "rfc": "REBL800101AAA",
                    },
                    "controllers": [
                        {"name": "Marta Molina", "rfc": "MOMA800101AAA"}
                    ],
                },
                "expedients": Expedients(),
            },
        )()
        roles = {row["role"]: row["rfc"] for row in screening_targets(entity)}
        self.assertEqual(
            roles,
            {
                "empresa": "ACM010101AAA",
                "representante": "REBL800101AAA",
                "beneficiario_controlador": "MOMA800101AAA",
                "socio": "LOPA800101AAA",
                "administrador_unico": "PEPL800101AAA",
            },
        )
        self.assertNotIn("OTRO010101AAA", roles.values())


class SearchLogTests(SimpleTestCase):
    def test_records_hits_per_list(self):
        from api.compliance.screening.agents import _record_search
        from api.compliance.screening.search_tool import (
            SearchWatchlistsResult,
            WatchlistHit,
        )

        log = []
        _record_search(
            log,
            SearchWatchlistsResult(
                terms=["XAXX010101000"],
                lists=["sat_69b", "onu_csnu"],
                hits=[
                    WatchlistHit(
                        list_slug="sat_69b",
                        reference_number="1",
                        primary_name="ACME",
                        record_type="entity",
                    )
                ],
            ),
        )
        self.assertEqual(log[0]["terms"], ["XAXX010101000"])
        self.assertEqual(log[0]["results"][0]["list_slug"], "sat_69b")
        self.assertEqual(log[0]["results"][0]["hit_count"], 1)
        self.assertEqual(log[0]["results"][1]["list_slug"], "onu_csnu")
        self.assertEqual(log[0]["results"][1]["hit_count"], 0)
        self.assertTrue(log[0]["checked_at"])


class FetchUrlToolTests(SimpleTestCase):
    def test_rejects_non_http_url(self):
        from api.ai_layers.tools.fetch_url import fetch_url_impl, is_http_url

        self.assertFalse(is_http_url("ftp://example.com/x"))
        result = fetch_url_impl("file:///etc/passwd")
        self.assertIsNone(result.markdown)
        self.assertEqual(result.message, "url must be http or https")


class VulnerableActivityTests(SimpleTestCase):
    def test_construction_matches_real_estate_notice(self):
        from api.compliance.risk.activities import match_vulnerable_activity

        match = match_vulnerable_activity("Otras construcciones de ingeniería civil")
        self.assertIsNotNone(match)
        self.assertEqual(match["fraction"], "V")
        self.assertEqual(match["keyword"], "construc")
        self.assertEqual(match["notice_uma"], 8025)
        self.assertGreater(match["notice_mxn"], 941000)

    def test_blank_fraction_uses_the_detection(self):
        from types import SimpleNamespace

        from api.compliance.risk.activities import resolve_vulnerable_activity

        entity = SimpleNamespace(
            metadata={"economic_activity": "construcción", "vulnerable_activity_fraction": ""},
            current_expedient=lambda: None,
        )
        match = resolve_vulnerable_activity(entity)
        self.assertEqual(match["fraction"], "V")

    def test_explicit_none_is_not_vulnerable(self):
        from types import SimpleNamespace

        from api.compliance.risk.activities import resolve_vulnerable_activity

        entity = SimpleNamespace(
            metadata={
                "economic_activity": "construcción",
                "vulnerable_activity_fraction": "none",
            },
            current_expedient=lambda: None,
        )
        self.assertIsNone(resolve_vulnerable_activity(entity))

    def test_identification_requires_vulnerable_activity_choice(self):
        from api.compliance.pld_metadata import identification_is_complete

        metadata = {
            "legal_name": "ACME SA",
            "constitution_date": "2020-01-01",
            "rfc": "AAA010101AAA",
            "economic_activity": "Construcción",
            "address": {
                "country": "MX",
                "postal_code": "01000",
                "state": "Ciudad de México",
                "municipality": "Álvaro Obregón",
                "city": "Ciudad de México",
                "neighborhood": "Centro",
                "street": "Calle Uno",
                "exterior_number": "1",
            },
            "representative": {
                "given_names": "Ana",
                "surnames": "Lopez",
                "identification": {
                    "document_type": "ine",
                    "document_number": "123",
                },
            },
            "controllers": [{"name": "Ana Lopez", "email": "ana@example.com"}],
        }
        self.assertFalse(identification_is_complete("persona_moral", metadata))
        metadata["vulnerable_activity_fraction"] = ""
        self.assertFalse(identification_is_complete("persona_moral", metadata))
        metadata["vulnerable_activity_fraction"] = "none"
        self.assertFalse(identification_is_complete("persona_moral", metadata))
        metadata["vulnerable_activity_fraction"] = "V"
        self.assertTrue(identification_is_complete("persona_moral", metadata))
        metadata["economic_activity"] = "Venta de abarrotes"
        metadata["vulnerable_activity_fraction"] = "none"
        self.assertTrue(identification_is_complete("persona_moral", metadata))

    def test_chosen_fraction_overrides_guess(self):
        from types import SimpleNamespace

        from api.compliance.risk.activities import resolve_vulnerable_activity

        entity = SimpleNamespace(
            metadata={
                "economic_activity": "construcción",
                "vulnerable_activity_fraction": "XVI",
            },
            current_expedient=lambda: None,
        )
        match = resolve_vulnerable_activity(entity)
        self.assertEqual(match["fraction"], "XVI")


class PldMatrixScoreTests(SimpleTestCase):
    def test_pep_and_unsafe_city_raise_score(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from api.compliance.risk.matrix_score import score_pld_matrix

        table = {
            "weight_authenticity": 5,
            "weight_identity": 12,
            "weight_controller": 16,
            "weight_representative": 6,
            "weight_activity": 10,
            "weight_geography": 8,
            "weight_transactional": 12,
            "weight_integrity": 16,
            "weight_screening": 10,
            "weight_conduct": 5,
            "adjust_pep": 5,
            "adjust_vulnerable": 8,
            "adjust_third_party": 15,
            "adjust_foreign": 5,
            "adjust_controller_missing": 15,
            "adjust_mismatch": 20,
            "cutoff_yellow": 25,
            "cutoff_orange": 45,
            "cutoff_red": 65,
        }
        expedient = SimpleNamespace(
            prequalification_payload={"findings": []},
            screening_payload={"verdict": "clear", "hits": []},
            documents=SimpleNamespace(all=lambda: []),
        )
        entity = SimpleNamespace(
            person_type="persona_moral",
            metadata={
                "declares_pep": True,
                "third_party_payments": False,
                "foreign_operations": False,
                "address": {"city": "Colima"},
                "economic_activity": "Otras construcciones de ingeniería civil",
                "controllers": [{"name": "Ana"}],
            },
            current_expedient=lambda: expedient,
        )
        with patch("api.compliance.risk.matrix_score._points", return_value=table):
            result = score_pld_matrix(entity, expedient)
        self.assertEqual(result["city_index"], 17)
        self.assertTrue(result["vulnerable"])
        self.assertGreaterEqual(result["total"], 5)
        pep = next(row for row in result["adjustments"] if row["slug"] == "adjust_pep")
        self.assertEqual(pep["points"], 5)


class SignatoryTests(SimpleTestCase):
    def test_company_is_the_only_signer(self):
        from types import SimpleNamespace

        from api.compliance.packet.signatory import resolve_signatories

        entity = SimpleNamespace(
            person_type="persona_moral",
            email="firma@acme.com",
            user=None,
            id="x",
            metadata={
                "legal_name": "ACME SA",
                "rfc": "ACM010101AAA",
                "representative": {"given_names": "Ana", "surnames": "Lopez"},
                "controllers": [{"name": "Luis Perez", "email": "luis@bc.com"}],
            },
        )
        rows = resolve_signatories(entity)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "ACME SA")
        self.assertEqual(rows[0]["email"], "firma@acme.com")
        self.assertEqual(rows[0]["role"], "company")
        self.assertEqual(rows[0]["rfc"], "ACM010101AAA")

