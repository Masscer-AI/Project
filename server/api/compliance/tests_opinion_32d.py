"""32-D opinion: sentido, calendar month, and the cover lines."""

from __future__ import annotations

from datetime import date

from django.test import SimpleTestCase

from api.compliance.opinion_32d import (
    cover_lines,
    month_is_current_or_previous,
    parse_opinion_text,
)

SAMPLE = """
Opinión del cumplimiento de obligaciones fiscales
Nombre, denominación o razón social Sentido
GRUPO GASTRONOMICO SINTRA SA DE CV NEGATIVO
RFC Folio
GGS1611246XA 26NB3960930
Fecha y hora de emisión
02 de marzo de 2026 a las 04:51 horas
Se detectan omisiones en la presentación de las siguientes obligaciones que tiene registradas:
Declaración anual de ISR del ejercicio Personas morales.
2022 | 2023 | 2024
Información importante
Cadena Original
||GGS1611246XA|26NB3960930|02-03-2026|N||00001088888800000031||
"""


class Opinion32DTests(SimpleTestCase):
    def test_negative_march_is_outside_december(self):
        parsed = parse_opinion_text(SAMPLE, today=date(2026, 12, 16))
        self.assertEqual(parsed["sentido"], "negativo")
        self.assertEqual(parsed["issued_on"], "2026-03-02")
        self.assertFalse(parsed["accepted_month"])
        self.assertIn("Declaración anual de ISR", parsed["omissions"][0])
        self.assertIn("No ha presentado", parsed["summary"])

    def test_november_is_accepted_in_december(self):
        text = """
GRUPO EJEMPLO SA DE CV POSITIVO
Fecha y hora de emisión
02 de noviembre de 2026 a las 04:51 horas
Cadena Original
||ORG010101AAA|26NB0000001|02-11-2026|P||
"""
        parsed = parse_opinion_text(text, today=date(2026, 12, 16))
        self.assertEqual(parsed["sentido"], "positivo")
        self.assertTrue(parsed["accepted_month"])
        self.assertIn("al corriente", parsed["summary"])

    def test_october_is_not_accepted_in_december(self):
        self.assertFalse(
            month_is_current_or_previous(date(2026, 10, 31), date(2026, 12, 1))
        )
        self.assertTrue(
            month_is_current_or_previous(date(2026, 11, 1), date(2026, 12, 31))
        )
        self.assertTrue(
            month_is_current_or_previous(date(2025, 12, 2), date(2026, 1, 15))
        )

    def test_cover_says_when_the_file_is_missing(self):
        self.assertEqual(cover_lines(None), ["No cargada."])
