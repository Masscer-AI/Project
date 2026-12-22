from django.test import SimpleTestCase

from api.compliance.screening.subjects import subject_for_terms

SUBJECTS = [
    {"role": "empresa", "name": "BONANZA MEDICAL GROUP, S.A. de C.V.", "rfc": "BMG200303HH7", "source": "identification_form"},
    {"role": "representante", "name": "JESSICA PAOLA ARIAS GUZMAN", "rfc": "", "source": "identification_form"},
    {"role": "beneficiario_controlador", "name": "Jessica Paola Arias Guzman", "rfc": "", "source": "identification_form"},
    {"role": "socio", "name": "Jessica Paola Arias Guzmán", "rfc": "", "source": "matriz_accionaria"},
    {"role": "socio", "name": "Ángel Pedroza Balcázar", "rfc": "PEBA761022ELA", "source": "acta_constitutiva"},
    {"role": "administrador_unico", "name": "Ángel Pedroza Balcázar", "rfc": "", "source": "acta_constitutiva"},
]


class SubjectForTermsTests(SimpleTestCase):
    def test_rfc_term_names_its_owner_and_source(self):
        subject = subject_for_terms(SUBJECTS, ["BMG200303HH7"])
        self.assertEqual(subject["roles"], ["empresa"])
        self.assertEqual(subject["sources"], ["identification_form"])

    def test_rfc_term_merges_every_role_of_that_person(self):
        subject = subject_for_terms(SUBJECTS, ["PEBA761022ELA"])
        self.assertEqual(subject["roles"], ["socio", "administrador_unico"])
        self.assertEqual(subject["name"], "Ángel Pedroza Balcázar")

    def test_name_term_ignores_accents_and_case(self):
        subject = subject_for_terms(SUBJECTS, ["Angel Pedroza Balcazar"])
        self.assertEqual(subject["rfc"], "PEBA761022ELA")

    def test_same_person_from_form_and_share_matrix_is_one_subject(self):
        subject = subject_for_terms(SUBJECTS, ["Jessica Paola Arias Guzmán"])
        self.assertEqual(subject["roles"], ["representante", "beneficiario_controlador", "socio"])
        self.assertEqual(subject["sources"], ["identification_form", "matriz_accionaria"])
        self.assertEqual(subject["name"], "Jessica Paola Arias Guzman")

    def test_rfc_and_name_searches_of_one_person_share_a_key(self):
        by_rfc = subject_for_terms(SUBJECTS, ["PEBA761022ELA"])
        by_name = subject_for_terms(SUBJECTS, ["ANGEL PEDROZA BALCAZAR"])
        self.assertEqual(by_rfc["key"], by_name["key"])
        company = subject_for_terms(SUBJECTS, ["BMG200303HH7"])
        self.assertEqual(company["key"], subject_for_terms(SUBJECTS, ["BONANZA MEDICAL GROUP"])["key"])

    def test_partial_company_name_matches_the_company(self):
        subject = subject_for_terms(SUBJECTS, ["BONANZA MEDICAL GROUP"])
        self.assertEqual(subject["rfc"], "BMG200303HH7")

    def test_unknown_term_has_no_subject(self):
        self.assertIsNone(subject_for_terms(SUBJECTS, ["Persona Desconocida"]))
        self.assertIsNone(subject_for_terms(SUBJECTS, ["XAXX010101000"]))
