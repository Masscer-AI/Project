"""Article 17 fractions beyond vehicles, real estate and rent, and the invoice notice check."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from api.compliance.models import PLDAct
from api.compliance.risk.activities import activity_by_fraction, invoice_notice_check
from api.compliance.thresholds.engine import (
    ACTIVITIES,
    accumulation_findings,
    catalog_table,
    evaluate_act,
)

DAY = date(2026, 12, 10)


def _states(activity, base, vat=Decimal("0.00"), instrument="spei"):
    return {
        item["code"]: item["state"]
        for item in evaluate_act(activity, DAY, base, vat, instrument)
    }


class ArticleSeventeenCatalogTests(SimpleTestCase):
    def test_every_engine_activity_can_be_saved_on_an_act(self):
        self.assertEqual(set(ACTIVITIES), set(PLDAct.Activity.values))

    def test_jewelry_identifies_at_805_and_notices_at_1605(self):
        identify_line = Decimal("117.31") * 805
        notice_line = Decimal("117.31") * 1605

        below = _states("VI", identify_line - Decimal("0.01"))
        at_identify = _states("VI", identify_line)
        at_notice = _states("VI", notice_line)

        self.assertEqual(below["identify"], "no")
        self.assertEqual(at_identify["identify"], "yes")
        self.assertEqual(at_identify["individual_notice"], "no")
        self.assertEqual(at_notice["individual_notice"], "yes")

    def test_loans_always_identify_and_have_no_cash_rule(self):
        states = _states("IV", Decimal("1000.00"))

        self.assertEqual(states["identify"], "always")
        self.assertEqual(states["individual_notice"], "no")
        self.assertEqual(states["art32"], "na")
        self.assertEqual(states["cash"], "na")

    def test_art_paid_in_cash_above_3210_is_a_cash_finding(self):
        states = _states(
            "VII", Decimal("340000.00"), Decimal("54400.00"), instrument="cash"
        )

        self.assertEqual(states["art32"], "yes")
        self.assertEqual(states["cash"], "yes")

    def test_custody_without_a_value_goes_to_review_not_missing(self):
        states = _states("X", None, None)

        self.assertEqual(states["identify"], "always")
        self.assertEqual(states["individual_notice"], "review")

    def test_professional_services_notice_needs_a_person(self):
        self.assertEqual(_states("XI", Decimal("50000.00"))["individual_notice"], "review")

    def test_other_notary_acts_always_notice(self):
        self.assertEqual(_states("XII", Decimal("1.00"))["individual_notice"], "always")

    def test_virtual_asset_operation_notices_from_210_uma(self):
        line = Decimal("117.31") * 210

        self.assertEqual(_states("XVI", line)["individual_notice"], "yes")
        self.assertEqual(_states("XVI", line - Decimal("0.01"))["individual_notice"], "no")

    def test_appraisals_do_not_accumulate(self):
        acts = [
            {"id": "a", "activity": "XII-B-a", "legal_date": DAY, "base_mxn": Decimal("100.00")},
            {"id": "b", "activity": "XII-B-a", "legal_date": DAY, "base_mxn": Decimal("100.00")},
        ]

        self.assertEqual(accumulation_findings(acts), {})


class CatalogTableTests(SimpleTestCase):
    def test_table_shows_pesos_for_the_day_and_marks_rules_without_amounts(self):
        rows = {row["code"]: row for row in catalog_table(DAY)}

        self.assertEqual(len(rows), len(ACTIVITIES))
        self.assertEqual(rows["VIII"]["identify"], {"operator": ">=", "umas": 3210, "mxn": "376565.10"})
        self.assertEqual(rows["XV"]["identify"]["operator"], ">")
        self.assertEqual(rows["IV"]["identify"]["operator"], "always")
        self.assertEqual(rows["XI"]["notice"]["operator"], "condition")
        self.assertIsNone(rows["IV"]["art32"])
        self.assertIn("comisión", rows["XVI"]["note"])


class InvoiceNoticeCheckTests(SimpleTestCase):
    def setUp(self):
        self.vehicles = activity_by_fraction("VIII")

    def test_taxes_do_not_push_an_invoice_over_the_notice(self):
        check = invoice_notice_check(
            self.vehicles,
            {"subtotal": "700000.00", "taxes": "112000.00", "total": "812000.00", "issued_at": "2026-12-10"},
        )

        self.assertEqual(check["state"], "under")
        self.assertEqual(Decimal(check["limit_mxn"]), Decimal("753130.20"))

    def test_an_invoice_equal_to_the_notice_amount_reaches_it(self):
        check = invoice_notice_check(
            self.vehicles, {"subtotal": "753130.20", "issued_at": "2026-12-10"}
        )

        self.assertEqual(check["state"], "over")

    def test_uses_the_uma_of_the_invoice_date(self):
        check = invoice_notice_check(
            self.vehicles, {"subtotal": "740000", "issued_at": "2026-01-15"}
        )

        self.assertEqual(check["uma"], "113.14")
        self.assertEqual(check["state"], "over")

    def test_foreign_currency_or_missing_amount_stays_pending(self):
        usd = invoice_notice_check(self.vehicles, {"subtotal": "900000", "currency": "USD"})
        empty = invoice_notice_check(self.vehicles, {})

        self.assertEqual(usd["state"], "pending")
        self.assertEqual(empty["state"], "pending")

    def test_activity_without_a_notice_amount_has_no_check(self):
        self.assertIsNone(invoice_notice_check(activity_by_fraction("XI"), {"subtotal": "1"}))
