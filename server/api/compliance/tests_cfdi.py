"""CFDI bulk import: one UUID, RFC pair, and separate invoice and payment totals."""

from __future__ import annotations

import io
import zipfile
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from api.ai_layers.models import LanguageModel
from api.authenticate.models import Organization, Token, UserProfile
from api.consumption.models import Currency
from api.providers.models import AIProvider


ORG_RFC = "ORG010101AAA"
CLIENT_RFC = "CLI010101AAA"
OTHER_RFC = "OTR010101AAA"
INVOICE_UUID = "11111111-1111-1111-1111-111111111111"
PAYMENT_UUID = "22222222-2222-2222-2222-222222222222"
CREDIT_UUID = "33333333-3333-3333-3333-333333333333"
OTHER_UUID = "44444444-4444-4444-4444-444444444444"


def _bootstrap():
    Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
    provider, _ = AIProvider.objects.get_or_create(name="OpenAI-folio")
    LanguageModel.objects.get_or_create(
        slug="gpt-folio",
        defaults={"provider": provider, "name": "GPT Folio"},
    )


def cfdi_xml(
    *,
    uuid: str,
    voucher_type: str,
    issuer: str,
    receiver: str,
    total: str,
    subtotal: str | None = None,
    payment: str | None = None,
    fecha: str = "2026-01-15T12:00:00",
) -> bytes:
    subtotal = subtotal if subtotal is not None else total
    payment_xml = ""
    extra_ns = ""
    if voucher_type == "P":
        extra_ns = ' xmlns:pago20="http://www.sat.gob.mx/Pagos20"'
        payment_xml = (
            "<pago20:Pagos Version='2.0'>"
            f"<pago20:Pago FechaPago='{fecha}' MonedaP='MXN' Monto='{payment or total}'/>"
            "</pago20:Pagos>"
        )
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4"
 xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital"{extra_ns}
 Version="4.0" Fecha="{fecha}" SubTotal="{subtotal}" Total="{total}"
 Moneda="{'XXX' if voucher_type == 'P' else 'MXN'}" TipoDeComprobante="{voucher_type}">
  <cfdi:Emisor Rfc="{issuer}" Nombre="Emisor"/>
  <cfdi:Receptor Rfc="{receiver}" Nombre="Receptor"/>
  <cfdi:Complemento>
    {payment_xml}
    <tfd:TimbreFiscalDigital UUID="{uuid}" FechaTimbrado="{fecha}"/>
  </cfdi:Complemento>
</cfdi:Comprobante>
"""
    return xml.encode("utf-8")


def _zip_of(*parts: tuple[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in parts:
            archive.writestr(name, data)
    return buffer.getvalue()


class CfdiParseTests(SimpleTestCase):
    def test_invoice_and_payment_stay_separate_fields(self):
        from api.compliance.cfdi.parse import parse_cfdi

        invoice = parse_cfdi(
            cfdi_xml(
                uuid=INVOICE_UUID,
                voucher_type="I",
                issuer=ORG_RFC,
                receiver=CLIENT_RFC,
                total="100000.00",
            )
        )
        payment = parse_cfdi(
            cfdi_xml(
                uuid=PAYMENT_UUID,
                voucher_type="P",
                issuer=ORG_RFC,
                receiver=CLIENT_RFC,
                total="0",
                payment="40000.00",
            )
        )
        self.assertEqual(invoice.total, Decimal("100000.00"))
        self.assertEqual(invoice.payment_amount, Decimal("0.00"))
        self.assertEqual(payment.total, Decimal("0.00"))
        self.assertEqual(payment.payment_amount, Decimal("40000.00"))
        self.assertEqual(payment.currency, "MXN")


class CfdiImportTests(TestCase):
    def setUp(self):
        from api.compliance.models import PLDEntity, PLDExpedient, PLDPersonType

        _bootstrap()
        self.owner = User.objects.create_user(
            username="cfdi-owner", email="cfdi-owner@test.com", password="x"
        )
        self.invitee = User.objects.create_user(
            username="cfdi-invitee", email="cfdi-invitee@test.com", password="x"
        )
        self.other = User.objects.create_user(
            username="cfdi-other", email="cfdi-other@test.com", password="x"
        )
        self.org = Organization.objects.create(
            name="CFDI Org",
            owner=self.owner,
            pld_access_enabled=True,
        )
        UserProfile.objects.update_or_create(
            user=self.owner,
            defaults={"organization": self.org},
        )
        self.owner_token = Token.objects.create(user=self.owner)
        self.invitee_token = Token.objects.create(user=self.invitee)
        self.other_token = Token.objects.create(user=self.other)
        self.client = APIClient()
        self.self_entity = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=None,
            user=self.owner,
            metadata={"legal_name": "CFDI Org SA", "rfc": ORG_RFC},
        )
        self.entity = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship="cliente",
            user=self.invitee,
            email="cliente@example.com",
            operations_requested=True,
            metadata={"legal_name": "Cliente SA", "rfc": CLIENT_RFC},
        )
        self.expedient = PLDExpedient.objects.create(
            organization=self.org,
            entity=self.entity,
        )

    def _auth(self, token):
        return f"Token {token.key}"

    def _import_zip(self, payload: bytes, name: str = "lote.zip"):
        from api.compliance.cfdi.import_batch import import_cfdi_batch
        from api.compliance.models import PLDCfdiBatch

        batch = PLDCfdiBatch(
            organization=self.org,
            entity=self.entity,
            uploaded_by=self.owner,
            source=PLDCfdiBatch.Source.ORG,
            original_filename=name,
        )
        batch.file.save(name, ContentFile(payload), save=False)
        batch.save()
        import_cfdi_batch(str(batch.id))
        batch.refresh_from_db()
        return batch

    def test_invoice_and_payment_are_not_added_together(self):
        batch = self._import_zip(
            _zip_of(
                (
                    "invoice.xml",
                    cfdi_xml(
                        uuid=INVOICE_UUID,
                        voucher_type="I",
                        issuer=ORG_RFC,
                        receiver=CLIENT_RFC,
                        total="100000.00",
                    ),
                ),
                (
                    "payment.xml",
                    cfdi_xml(
                        uuid=PAYMENT_UUID,
                        voucher_type="P",
                        issuer=ORG_RFC,
                        receiver=CLIENT_RFC,
                        total="0",
                        payment="40000.00",
                        fecha="2026-02-01T12:00:00",
                    ),
                ),
            )
        )
        self.assertEqual(batch.accepted_count, 2)
        listed = self.client.get(
            f"/v1/compliance/entities/{self.entity.id}/cfdi-operations/",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        self.assertEqual(listed.status_code, 200)
        body = listed.json()
        self.assertEqual(body["coverage"], "ready")
        self.assertEqual(body["totals"][0]["issued_gross"], "100000.00")
        self.assertEqual(body["totals"][0]["collections"], "40000.00")
        self.assertEqual(body["totals"][0]["payments"], "0.00")
        self.assertNotEqual(
            body["totals"][0]["issued_gross"],
            "140000.00",
        )

    def test_reimport_does_not_change_sums_and_credit_note_is_an_adjustment(self):
        first = _zip_of(
            (
                "invoice.xml",
                cfdi_xml(
                    uuid=INVOICE_UUID,
                    voucher_type="I",
                    issuer=ORG_RFC,
                    receiver=CLIENT_RFC,
                    total="100000.00",
                ),
            ),
            (
                "payment.xml",
                cfdi_xml(
                    uuid=PAYMENT_UUID,
                    voucher_type="P",
                    issuer=ORG_RFC,
                    receiver=CLIENT_RFC,
                    total="0",
                    payment="40000.00",
                ),
            ),
        )
        self._import_zip(first)
        again = self._import_zip(first, name="otra-vez.zip")
        self.assertEqual(again.duplicate_count, 2)
        self.assertEqual(again.accepted_count, 0)
        credit = self._import_zip(
            cfdi_xml(
                uuid=CREDIT_UUID,
                voucher_type="E",
                issuer=ORG_RFC,
                receiver=CLIENT_RFC,
                total="10000.00",
            ),
            name="nota.xml",
        )
        self.assertEqual(credit.accepted_count, 1)
        listed = self.client.get(
            f"/v1/compliance/entities/{self.entity.id}/cfdi-operations/",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        row = listed.json()["totals"][0]
        self.assertEqual(row["issued_gross"], "100000.00")
        self.assertEqual(row["issued_adjustments"], "10000.00")
        self.assertEqual(row["issued_net"], "90000.00")
        self.assertEqual(row["collections"], "40000.00")

    def test_same_uuid_with_a_different_total_is_a_conflict(self):
        self._import_zip(
            cfdi_xml(
                uuid=INVOICE_UUID,
                voucher_type="I",
                issuer=ORG_RFC,
                receiver=CLIENT_RFC,
                total="100000.00",
            ),
            name="uno.xml",
        )
        second = self._import_zip(
            cfdi_xml(
                uuid=INVOICE_UUID,
                voucher_type="I",
                issuer=ORG_RFC,
                receiver=CLIENT_RFC,
                total="50000.00",
            ),
            name="dos.xml",
        )
        self.assertEqual(second.conflict_count, 1)
        self.assertEqual(second.accepted_count, 0)
        listed = self.client.get(
            f"/v1/compliance/entities/{self.entity.id}/cfdi-operations/",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        self.assertEqual(listed.json()["totals"][0]["issued_gross"], "100000.00")

    def test_a_third_rfc_is_out_of_scope(self):
        batch = self._import_zip(
            _zip_of(
                (
                    "ours.xml",
                    cfdi_xml(
                        uuid=INVOICE_UUID,
                        voucher_type="I",
                        issuer=ORG_RFC,
                        receiver=CLIENT_RFC,
                        total="100000.00",
                    ),
                ),
                (
                    "theirs.xml",
                    cfdi_xml(
                        uuid=OTHER_UUID,
                        voucher_type="I",
                        issuer=ORG_RFC,
                        receiver=OTHER_RFC,
                        total="999.00",
                    ),
                ),
            )
        )
        self.assertEqual(batch.accepted_count, 1)
        self.assertEqual(batch.out_of_scope_count, 1)
        from api.compliance.models import PLDCfdiVoucher

        self.assertFalse(PLDCfdiVoucher.objects.filter(uuid=OTHER_UUID).exists())

    def test_missing_rfc_links_nothing(self):
        self.entity.metadata = {"legal_name": "Cliente SA"}
        self.entity.save()
        batch = self._import_zip(
            cfdi_xml(
                uuid=INVOICE_UUID,
                voucher_type="I",
                issuer=ORG_RFC,
                receiver=CLIENT_RFC,
                total="100000.00",
            ),
            name="sin-rfc.xml",
        )
        self.assertEqual(batch.status, "partial")
        self.assertEqual(batch.error, "pending-rfc")
        self.assertEqual(batch.accepted_count, 0)
        listed = self.client.get(
            f"/v1/compliance/entities/{self.entity.id}/cfdi-operations/",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        self.assertEqual(listed.json()["coverage"], "pending_rfc")
        self.assertEqual(listed.json()["totals"], [])

    def test_no_upload_leaves_the_expedient_usable(self):
        self.entity.operations_requested = False
        self.entity.save()
        listed = self.client.get(
            "/v1/compliance/entities/",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        self.assertEqual(listed.status_code, 200)
        row = next(item for item in listed.json()["results"] if item["relationship"])
        self.assertEqual(row["expedient"]["status"], "data_collection")
        operations = self.client.get(
            f"/v1/compliance/entities/{self.entity.id}/cfdi-operations/",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        self.assertEqual(operations.json()["coverage"], "not_analyzed")
        skipped = self.client.patch(
            f"/v1/compliance/my-expedients/{self.entity.id}/",
            {"action": "skip_operations"},
            format="json",
            HTTP_AUTHORIZATION=self._auth(self.invitee_token),
        )
        self.assertEqual(skipped.status_code, 403)
        self.entity.operations_requested = True
        self.entity.save()
        skipped = self.client.patch(
            f"/v1/compliance/my-expedients/{self.entity.id}/",
            {"action": "skip_operations"},
            format="json",
            HTTP_AUTHORIZATION=self._auth(self.invitee_token),
        )
        self.assertEqual(skipped.status_code, 200)
        self.assertEqual(skipped.json()["operations"]["coverage"], "not_analyzed")
        self.assertTrue(skipped.json()["operations_skipped"])
        self.expedient.refresh_from_db()
        self.assertEqual(self.expedient.status, "data_collection")

    def test_invitee_cannot_read_another_counterparty(self):
        from api.compliance.models import PLDEntity, PLDPersonType

        other_entity = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship="proveedor",
            email="otro@example.com",
            metadata={"legal_name": "Otro SA", "rfc": OTHER_RFC},
        )
        self._import_zip(
            cfdi_xml(
                uuid=INVOICE_UUID,
                voucher_type="I",
                issuer=ORG_RFC,
                receiver=CLIENT_RFC,
                total="100000.00",
            ),
            name="solo.xml",
        )
        mine = self.client.get(
            "/v1/compliance/my-expedients/",
            HTTP_AUTHORIZATION=self._auth(self.invitee_token),
        )
        self.assertEqual(mine.status_code, 200)
        ids = [row["id"] for row in mine.json()["results"]]
        self.assertIn(str(self.entity.id), ids)
        self.assertNotIn(str(other_entity.id), ids)
        denied = self.client.post(
            f"/v1/compliance/my-expedients/{other_entity.id}/cfdi-batches/",
            {
                "file": SimpleUploadedFile(
                    "x.xml",
                    cfdi_xml(
                        uuid=OTHER_UUID,
                        voucher_type="I",
                        issuer=ORG_RFC,
                        receiver=OTHER_RFC,
                        total="5.00",
                    ),
                    content_type="application/xml",
                )
            },
            format="multipart",
            HTTP_AUTHORIZATION=self._auth(self.invitee_token),
        )
        self.assertEqual(denied.status_code, 404)
        foreign = self.client.get(
            f"/v1/compliance/entities/{self.entity.id}/cfdi-operations/",
            HTTP_AUTHORIZATION=self._auth(self.other_token),
        )
        self.assertEqual(foreign.status_code, 404)

    @patch("api.compliance.tasks.process_pld_cfdi_batch.delay")
    def test_upload_enqueues_import(self, delay):
        from api.compliance.cfdi.import_batch import import_cfdi_batch

        delay.side_effect = lambda batch_id: import_cfdi_batch(batch_id)
        uploaded = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/cfdi-batches/",
            {
                "file": SimpleUploadedFile(
                    "uno.xml",
                    cfdi_xml(
                        uuid=INVOICE_UUID,
                        voucher_type="I",
                        issuer=ORG_RFC,
                        receiver=CLIENT_RFC,
                        total="100000.00",
                    ),
                    content_type="application/xml",
                )
            },
            format="multipart",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        self.assertEqual(uploaded.status_code, 202)
        delay.assert_called_once()
        listed = self.client.get(
            f"/v1/compliance/entities/{self.entity.id}/cfdi-operations/",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        self.assertEqual(listed.json()["totals"][0]["issued_gross"], "100000.00")

    def test_missing_rfc_is_set_and_a_change_asks_first(self):
        self.entity.metadata = {"legal_name": "Cliente SA"}
        self.entity.save()
        self.self_entity.metadata = {"legal_name": "CFDI Org SA"}
        self.self_entity.save()
        saved = self.client.patch(
            f"/v1/compliance/entities/{self.entity.id}/",
            {"rfc": CLIENT_RFC, "organization_rfc": ORG_RFC},
            format="json",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        self.assertEqual(saved.status_code, 200)
        self.entity.refresh_from_db()
        self.self_entity.refresh_from_db()
        self.assertEqual(self.entity.metadata["rfc"], CLIENT_RFC)
        self.assertEqual(self.self_entity.metadata["rfc"], ORG_RFC)
        batch = self._import_zip(
            cfdi_xml(
                uuid=INVOICE_UUID,
                voucher_type="I",
                issuer=ORG_RFC,
                receiver=CLIENT_RFC,
                total="100000.00",
            ),
            name="ya-con-rfc.xml",
        )
        self.assertEqual(batch.accepted_count, 1)
        saved = self.client.patch(
            f"/v1/compliance/entities/{self.entity.id}/",
            {"rfc": "NEW010101AAA", "operations_requested": True},
            format="json",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )
        self.assertEqual(saved.status_code, 409)
        self.assertEqual(
            saved.json(),
            {"error": "rfc-change-needs-confirm", "reason_required": False, "vouchers": 1, "acts": 0},
        )
        self.entity.refresh_from_db()
        self.assertEqual(self.entity.metadata["rfc"], CLIENT_RFC)
        self.assertFalse(self.entity.operations_requested is False)

    def _stored_invoice_with_act(self):
        from api.compliance.models import PLDAct, PLDBankMovement, PLDCfdiVoucher

        self._import_zip(
            cfdi_xml(
                uuid=INVOICE_UUID,
                voucher_type="I",
                issuer=ORG_RFC,
                receiver=CLIENT_RFC,
                total="100000.00",
            ),
            name="uno.xml",
        )
        voucher = PLDCfdiVoucher.objects.get(uuid=INVOICE_UUID)
        act = PLDAct.objects.create(
            organization=self.org,
            entity=self.entity,
            voucher=voucher,
            activity="VIII",
            legal_date=date(2026, 1, 15),
            base_mxn=Decimal("100000.00"),
        )
        movement = PLDBankMovement.objects.create(
            organization=self.org,
            entity=self.entity,
            booked_on=date(2026, 1, 15),
            direction="credit",
            amount=Decimal("100000.00"),
            match_status="confirmed",
            voucher=voucher,
            act=act,
        )
        return voucher, act, movement

    def _patch(self, body):
        return self.client.patch(
            f"/v1/compliance/entities/{self.entity.id}/",
            body,
            format="json",
            HTTP_AUTHORIZATION=self._auth(self.owner_token),
        )

    def test_confirmed_counterparty_rfc_change_drops_the_old_invoices(self):
        from api.compliance.models import PLDAct, PLDCfdiVoucher

        _voucher, _act, movement = self._stored_invoice_with_act()
        asked = self._patch({"rfc": "NEW010101AAA"})
        self.assertEqual(asked.status_code, 409)
        self.assertEqual(asked.json()["vouchers"], 1)
        self.assertEqual(asked.json()["acts"], 1)
        changed = self._patch({"rfc": "NEW010101AAA", "rfc_change_confirmed": True})
        self.assertEqual(changed.status_code, 200, changed.content)
        self.entity.refresh_from_db()
        movement.refresh_from_db()
        self.assertEqual(self.entity.metadata["rfc"], "NEW010101AAA")
        self.assertEqual(self.entity.metadata["rfc_changes"][0]["previous_rfc"], CLIENT_RFC)
        self.assertEqual(self.entity.metadata["rfc_changes"][0]["removed_acts"], 1)
        self.assertFalse(PLDCfdiVoucher.objects.filter(entity=self.entity).exists())
        self.assertFalse(PLDAct.objects.filter(entity=self.entity).exists())
        self.assertEqual(movement.match_status, "unmatched")
        self.assertIsNone(movement.voucher_id)

    def test_signed_expedient_needs_a_reason_to_change_the_rfc(self):
        self.expedient.status = "signed"
        self.expedient.save()
        asked = self._patch({"rfc": "NEW010101AAA", "rfc_change_confirmed": True})
        self.assertEqual(asked.status_code, 409)
        self.assertTrue(asked.json()["reason_required"])
        changed = self._patch(
            {
                "rfc": "NEW010101AAA",
                "rfc_change_confirmed": True,
                "rfc_change_reason": "El RFC del formulario tenía un error de captura.",
            }
        )
        self.assertEqual(changed.status_code, 200, changed.content)
        self.entity.refresh_from_db()
        self.assertEqual(
            self.entity.metadata["rfc_changes"][0]["reason"],
            "El RFC del formulario tenía un error de captura.",
        )

    def test_confirmed_company_rfc_change_drops_invoices_of_every_counterparty(self):
        from api.compliance.models import PLDCfdiVoucher

        self._stored_invoice_with_act()
        asked = self._patch({"organization_rfc": "NEW010101AAA"})
        self.assertEqual(asked.status_code, 409)
        changed = self._patch({"organization_rfc": "NEW010101AAA", "rfc_change_confirmed": True})
        self.assertEqual(changed.status_code, 200, changed.content)
        self.self_entity.refresh_from_db()
        self.assertEqual(self.self_entity.metadata["rfc"], "NEW010101AAA")
        self.assertFalse(PLDCfdiVoucher.objects.filter(organization=self.org).exists())

    def test_rfc_change_without_invoices_needs_no_confirmation(self):
        changed = self._patch({"rfc": "NEW010101AAA"})
        self.assertEqual(changed.status_code, 200, changed.content)
        self.entity.refresh_from_db()
        self.assertEqual(self.entity.metadata["rfc"], "NEW010101AAA")

    def test_threshold_vouchers_show_direction_and_reviewed_act(self):
        self.entity.metadata = {**self.entity.metadata, "vulnerable_activity_fraction": "VIII"}
        self.entity.save()
        self._import_zip(
            _zip_of(
                (
                    "issued.xml",
                    cfdi_xml(
                        uuid=INVOICE_UUID,
                        voucher_type="I",
                        issuer=ORG_RFC,
                        receiver=CLIENT_RFC,
                        total="116000.00",
                        subtotal="100000.00",
                    ),
                ),
                (
                    "received.xml",
                    cfdi_xml(
                        uuid=OTHER_UUID,
                        voucher_type="I",
                        issuer=CLIENT_RFC,
                        receiver=ORG_RFC,
                        total="58000.00",
                        subtotal="50000.00",
                    ),
                ),
            )
        )
        url = f"/v1/compliance/entities/{self.entity.id}/thresholds/"
        auth = self._auth(self.owner_token)
        data = self.client.get(url, HTTP_AUTHORIZATION=auth).json()
        self.assertEqual(data["suggested_activity"], "VIII")
        directions = {item["uuid"]: item["direction"] for item in data["vouchers"]}
        self.assertEqual(directions, {INVOICE_UUID: "issued", OTHER_UUID: "received"})
        issued = next(item for item in data["vouchers"] if item["uuid"] == INVOICE_UUID)
        self.assertIsNone(issued["act_id"])
        created = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/acts/",
            {"activity": "VIII", "legal_date": "", "voucher_id": issued["id"]},
            format="json",
            HTTP_AUTHORIZATION=auth,
        )
        self.assertEqual(created.status_code, 201, created.content)
        act = created.json()["acts"][0]
        self.assertEqual(act["legal_date"], "2026-01-15")
        reviewed = next(item for item in created.json()["vouchers"] if item["uuid"] == INVOICE_UUID)
        self.assertEqual(reviewed["act_id"], act["id"])
