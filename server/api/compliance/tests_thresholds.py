"""Provisional article 17 and 32 checks, bank proposals, and the working report."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from api.ai_layers.models import LanguageModel
from api.authenticate.models import Organization, Token, UserProfile
from api.compliance.thresholds.engine import (
    accumulation_findings,
    beneficial_owner_check,
    evaluate_act,
)
from api.consumption.models import Currency
from api.providers.models import AIProvider


def _finding(findings, code):
    return next(item for item in findings if item["code"] == code)


class ThresholdEngineTests(SimpleTestCase):
    def test_vehicle_paid_by_spei_identifies_without_a_notice_or_cash(self):
        findings = evaluate_act(
            "VIII",
            date(2026, 12, 10),
            Decimal("740000.00"),
            Decimal("118400.00"),
            "spei",
        )
        self.assertEqual(_finding(findings, "identify")["state"], "yes")
        self.assertEqual(_finding(findings, "individual_notice")["state"], "no")
        self.assertEqual(_finding(findings, "art32")["state"], "yes")
        self.assertEqual(_finding(findings, "cash")["state"], "no")

    def test_rent_equal_to_the_line_does_not_identify(self):
        findings = evaluate_act(
            "XV",
            date(2026, 12, 10),
            Decimal("188282.55"),
            Decimal("0.00"),
            "spei",
        )
        self.assertEqual(_finding(findings, "identify")["state"], "no")

    def test_missing_amount_is_not_zero(self):
        findings = evaluate_act("VIII", date(2026, 12, 10), None, None, "unknown")
        self.assertEqual(_finding(findings, "identify")["state"], "missing")
        self.assertEqual(_finding(findings, "art32")["state"], "missing")
        self.assertEqual(_finding(findings, "cash")["state"], "no")

    def test_two_rents_accumulate_on_the_second_month(self):
        acts = [
            {
                "id": "a",
                "activity": "XV",
                "legal_date": date(2026, 11, 10),
                "base_mxn": Decimal("200000.00"),
            },
            {
                "id": "b",
                "activity": "XV",
                "legal_date": date(2026, 12, 10),
                "base_mxn": Decimal("200000.00"),
            },
        ]
        found = accumulation_findings(acts)
        self.assertEqual(found["b"]["state"], "yes")
        self.assertEqual(Decimal(found["b"]["amount"]), Decimal("400000.00"))

    def test_a_missing_percentage_is_not_treated_as_zero(self):
        result = beneficial_owner_check(
            "persona_moral",
            {"controllers": [{"name": "Ana", "ownership_percentage": None}]},
        )
        self.assertEqual(result["status"], "percentage_missing")


class PaymentApplicationTests(SimpleTestCase):
    def test_payment_keeps_the_document_amount_in_mxn(self):
        from api.compliance.cfdi.parse import parse_cfdi

        xml = """<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4"
 xmlns:pago20="http://www.sat.gob.mx/Pagos20"
 xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital"
 Version="4.0" Fecha="2026-12-10T12:00:00" SubTotal="0" Total="0"
 Moneda="XXX" TipoDeComprobante="P">
  <cfdi:Emisor Rfc="ORG010101AAA" Nombre="Emisor"/>
  <cfdi:Receptor Rfc="CLI010101AAA" Nombre="Receptor"/>
  <cfdi:Complemento>
    <pago20:Pagos Version="2.0">
      <pago20:Pago FechaPago="2026-12-10T12:00:00" MonedaP="EUR" TipoCambioP="20.10" Monto="100.00">
        <pago20:DoctoRelacionado IdDocumento="11111111-1111-1111-1111-111111111111"
         MonedaDR="USD" EquivalenciaDR="1.0466" ImpPagado="104.66"/>
      </pago20:Pago>
    </pago20:Pagos>
    <tfd:TimbreFiscalDigital UUID="22222222-2222-2222-2222-222222222222" FechaTimbrado="2026-12-10T12:00:00"/>
  </cfdi:Complemento>
</cfdi:Comprobante>
"""
        parsed = parse_cfdi(xml.encode())
        applied = parsed.payment_applications[0]
        self.assertEqual(applied.fiscal_mxn, Decimal("2010.00"))


class ThresholdApiTests(TestCase):
    def setUp(self):
        from api.compliance.models import PLDEntity, PLDPersonType

        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        provider, _ = AIProvider.objects.get_or_create(name="OpenAI-threshold")
        LanguageModel.objects.get_or_create(
            slug="gpt-threshold",
            defaults={"provider": provider, "name": "GPT Threshold"},
        )
        self.owner = User.objects.create_user(
            username="threshold-owner", email="threshold-owner@test.com", password="x"
        )
        self.invitee = User.objects.create_user(
            username="threshold-invitee", email="threshold-invitee@test.com", password="x"
        )
        self.org = Organization.objects.create(
            name="Threshold Org",
            owner=self.owner,
            pld_access_enabled=True,
        )
        UserProfile.objects.update_or_create(
            user=self.owner,
            defaults={"organization": self.org},
        )
        self.owner_token = Token.objects.create(user=self.owner)
        self.invitee_token = Token.objects.create(user=self.invitee)
        self.client = APIClient()
        self.entity = PLDEntity.objects.create(
            organization=self.org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship="cliente",
            user=self.invitee,
            metadata={
                "legal_name": "Cliente SA",
                "rfc": "CLI010101AAA",
                "controllers": [{"name": "Ana"}],
            },
        )

    def _auth(self, token):
        return f"Token {token.key}"

    def test_vehicle_act_report_and_bank_proposal(self):
        self.client.credentials(HTTP_AUTHORIZATION=self._auth(self.owner_token))
        created = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/acts/",
            {
                "activity": "VIII",
                "legal_date": "2026-12-10",
                "base_mxn": "740000.00",
                "vat_mxn": "118400.00",
                "instrument": "spei",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201)
        findings = {item["code"]: item["state"] for item in created.json()["acts"][0]["findings"]}
        self.assertEqual(findings["identify"], "yes")
        self.assertEqual(findings["individual_notice"], "no")
        self.assertEqual(findings["art32"], "yes")
        self.assertEqual(findings["cash"], "no")
        self.assertEqual(created.json()["catalog"]["status"], "provisional")
        self.assertEqual(created.json()["beneficial_owner"]["status"], "percentage_missing")

        uploaded = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/bank-movements/",
            {
                "file": SimpleUploadedFile(
                    "banco.csv",
                    "fecha,tipo,importe,moneda,referencia\n2026-12-10,abono,858400.00,MXN,SPEI\n".encode(),
                    content_type="text/csv",
                )
            },
        )
        self.assertEqual(uploaded.status_code, 201)
        movement = uploaded.json()["movements"][0]
        self.assertEqual(movement["match_status"], "proposed")
        self.assertEqual(movement["act_id"], created.json()["acts"][0]["id"])

        confirmed = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/bank-movements/{movement['id']}/confirm/",
            {},
            format="json",
        )
        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(confirmed.json()["movements"][0]["match_status"], "confirmed")

        report = self.client.get(
            f"/v1/compliance/entities/{self.entity.id}/thresholds/report/"
        )
        self.assertEqual(report.status_code, 200)
        text = report.content.decode()
        self.assertIn("provisionales", text)
        self.assertIn("Sí identifica.", text)
        self.assertIn("No genera aviso individual.", text)
        self.assertIn("No hay hallazgo de efectivo.", text)
        self.assertIn("Contrato: omitido.", text)

    def test_two_matching_acts_stay_unconfirmed(self):
        self.client.credentials(HTTP_AUTHORIZATION=self._auth(self.owner_token))
        body = {
            "activity": "VIII",
            "legal_date": "2026-12-10",
            "base_mxn": "100.00",
            "vat_mxn": "16.00",
            "instrument": "spei",
        }
        self.client.post(f"/v1/compliance/entities/{self.entity.id}/acts/", body, format="json")
        self.client.post(f"/v1/compliance/entities/{self.entity.id}/acts/", body, format="json")
        uploaded = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/bank-movements/",
            {
                "file": SimpleUploadedFile(
                    "banco.csv",
                    "fecha,tipo,importe,moneda,referencia\n2026-12-10,abono,116.00,MXN,SPEI\n".encode(),
                )
            },
        )
        self.assertEqual(uploaded.json()["movements"][0]["match_status"], "ambiguous")

    def test_profile_deviation_and_review_note(self):
        self.client.credentials(HTTP_AUTHORIZATION=self._auth(self.owner_token))
        created = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/acts/",
            {
                "activity": "XV",
                "legal_date": "2026-12-01",
                "base_mxn": "200000.00",
                "vat_mxn": "0.00",
                "instrument": "spei",
            },
            format="json",
        )
        act_id = created.json()["acts"][0]["id"]
        profile = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/threshold-profile/",
            {"declared_monthly_mxn": "100000.00"},
            format="json",
        )
        self.assertEqual(profile.json()["profile"]["status"], "deviation")
        review = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/threshold-reviews/",
            {"act_id": act_id, "finding_code": "identify", "note": "Revisado con el contrato."},
            format="json",
        )
        self.assertEqual(review.status_code, 201)
        self.assertEqual(review.json()["reviews"][0]["catalog_version"], "1.1.0-candidate")

    def test_a_text_statement_pdf_proposes_the_same_match(self):
        import fitz

        self.client.credentials(HTTP_AUTHORIZATION=self._auth(self.owner_token))
        self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/acts/",
            {
                "activity": "VIII",
                "legal_date": "2026-12-10",
                "base_mxn": "740000.00",
                "vat_mxn": "118400.00",
                "instrument": "spei",
            },
            format="json",
        )
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "10/12/2026 SPEI RECIBIDO 858,400.00 ABONO")
        payload = document.tobytes()
        document.close()
        uploaded = self.client.post(
            f"/v1/compliance/entities/{self.entity.id}/bank-movements/",
            {"file": SimpleUploadedFile("estado.pdf", payload, content_type="application/pdf")},
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.content)
        movement = uploaded.json()["movements"][0]
        self.assertEqual(movement["match_status"], "proposed")
        self.assertEqual(movement["amount"], "858400.00")

    def test_invitee_cannot_read_thresholds(self):
        self.client.credentials(HTTP_AUTHORIZATION=self._auth(self.invitee_token))
        response = self.client.get(f"/v1/compliance/entities/{self.entity.id}/thresholds/")
        self.assertEqual(response.status_code, 404)
