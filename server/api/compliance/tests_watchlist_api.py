from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.ai_layers.models import LanguageModel
from api.authenticate.models import Organization, Role, RoleAssignment, Token, UserProfile
from api.compliance.models import (
    WatchlistListSlug,
    WatchlistRecord,
    WatchlistSnapshot,
    WatchlistSnapshotStatus,
)
from api.compliance.watchlists.normalize import fold_text
from api.consumption.models import Currency
from api.providers.models import AIProvider


def _bootstrap():
    Currency.objects.get_or_create(
        name="Compute Unit", defaults={"one_usd_is": 1000}
    )
    provider, _ = AIProvider.objects.get_or_create(name="OpenAI-watchlist-api")
    LanguageModel.objects.get_or_create(
        slug="gpt-watchlist-api",
        defaults={"provider": provider, "name": "GPT Watchlist API"},
    )


def _snapshot(slug, *, current, count, generated, name, reference, raw=None):
    snap = WatchlistSnapshot.objects.create(
        list_slug=slug,
        source_url="https://example.test/list.csv",
        file_sha256=f"{slug}-{current}-{reference}",
        date_generated=generated,
        status=WatchlistSnapshotStatus.SUCCEEDED,
        is_current=current,
        record_count=count,
    )
    WatchlistRecord.objects.create(
        snapshot=snap,
        record_type="entity",
        reference_number=reference,
        primary_name=name,
        listed_on="06/11/2026",
        search_document=fold_text(f"{reference} {name}"),
        raw=raw or {},
    )


class WatchlistCatalogApiTests(TestCase):
    def setUp(self):
        _bootstrap()
        self.owner = User.objects.create_user(
            username="watchlist-owner",
            email="watchlist-owner@test.com",
            password="x",
        )
        self.org = Organization.objects.create(
            name="Watchlist Org",
            owner=self.owner,
            pld_access_enabled=True,
        )
        UserProfile.objects.update_or_create(
            user=self.owner,
            defaults={"organization": self.org},
        )
        self.token = Token.objects.create(user=self.owner)
        self.client = APIClient()
        self.auth = {"HTTP_AUTHORIZATION": f"Token {self.token.key}"}
        _snapshot(
            WatchlistListSlug.SAT_69B,
            current=False,
            count=1,
            generated="01/01/2020",
            name="Vieja SA",
            reference="VIE010101AAA",
        )
        _snapshot(
            WatchlistListSlug.SAT_69B,
            current=True,
            count=14820,
            generated="06/11/2026",
            name="Taller del Norte SA",
            reference="TAN010101AAA",
            raw={"situacion del contribuyente": "Definitivo"},
        )
        _snapshot(
            WatchlistListSlug.SAT_69_FIRMES,
            current=True,
            count=40,
            generated="02/11/2026",
            name="Creditos Firmes SA",
            reference="FIR010101AAA",
        )

    def test_catalog_shows_current_lists_only(self):
        response = self.client.get("/v1/compliance/watchlists/", **self.auth)
        self.assertEqual(response.status_code, 200)
        rows = {row["list_slug"]: row for row in response.json()["results"]}
        self.assertEqual(set(rows), set(WatchlistListSlug.values))
        current = rows[WatchlistListSlug.SAT_69B]
        self.assertEqual(current["record_count"], 14820)
        self.assertEqual(current["date_generated"], "06/11/2026")
        self.assertTrue(current["ingested_at"])
        self.assertEqual(rows[WatchlistListSlug.ONU_CSNU]["record_count"], 0)
        self.assertIsNone(rows[WatchlistListSlug.ONU_CSNU]["ingested_at"])

    def test_name_search_uses_the_current_list(self):
        response = self.client.get(
            "/v1/compliance/watchlists/search/",
            {"q": "Taller Norte"},
            **self.auth,
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["truncated"])
        self.assertEqual(len(body["results"]), 1)
        hit = body["results"][0]
        self.assertEqual(hit["primary_name"], "Taller del Norte SA")
        self.assertEqual(hit["reference_number"], "TAN010101AAA")
        self.assertEqual(hit["situation"], "Definitivo")
        self.assertEqual(hit["list_slug"], WatchlistListSlug.SAT_69B)

    def test_name_on_an_rfc_list_needs_that_list(self):
        missed = self.client.get(
            "/v1/compliance/watchlists/search/",
            {"q": "Creditos Firmes"},
            **self.auth,
        )
        self.assertEqual(missed.status_code, 200)
        self.assertEqual(missed.json()["results"], [])
        found = self.client.get(
            "/v1/compliance/watchlists/search/",
            {"q": "Creditos Firmes", "list": WatchlistListSlug.SAT_69_FIRMES},
            **self.auth,
        )
        self.assertEqual(found.status_code, 200)
        self.assertEqual(found.json()["results"][0]["reference_number"], "FIR010101AAA")

    def test_rfc_search_checks_every_sat_list(self):
        response = self.client.get(
            "/v1/compliance/watchlists/search/",
            {"q": "FIR010101AAA"},
            **self.auth,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["results"][0]["list_slug"],
            WatchlistListSlug.SAT_69_FIRMES,
        )

    def test_short_or_unknown_list_is_rejected(self):
        short = self.client.get(
            "/v1/compliance/watchlists/search/",
            {"q": "ab"},
            **self.auth,
        )
        self.assertEqual(short.status_code, 400)
        self.assertEqual(short.json()["error"], "invalid-query")
        unknown = self.client.get(
            "/v1/compliance/watchlists/search/",
            {"q": "Taller Norte", "list": "not-a-list"},
            **self.auth,
        )
        self.assertEqual(unknown.status_code, 400)
        self.assertEqual(unknown.json()["error"], "unknown-list")

    def test_records_page_shows_the_current_list(self):
        response = self.client.get(
            "/v1/compliance/watchlists/sat_69b/records/",
            **self.auth,
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["column_kind"], "fields")
        self.assertEqual(body["total"], 1)
        self.assertEqual(body["records"][0]["data"]["name"], "Taller del Norte SA")
        self.assertEqual(body["records"][0]["data"]["reference"], "TAN010101AAA")
        missed = self.client.get(
            "/v1/compliance/watchlists/sat_69b/records/",
            {"q": "Vieja"},
            **self.auth,
        )
        self.assertEqual(missed.json()["total"], 0)
        found = self.client.get(
            "/v1/compliance/watchlists/sat_69b/records/",
            {"q": "Taller"},
            **self.auth,
        )
        self.assertEqual(found.json()["total"], 1)

    def test_source_table_keeps_the_file_columns(self):
        snap = WatchlistSnapshot.objects.create(
            list_slug=WatchlistListSlug.OFAC_SDN,
            source_url="https://example.test/sdn.xml",
            file_sha256="ofac-browse",
            status=WatchlistSnapshotStatus.SUCCEEDED,
            is_current=True,
            record_count=1,
        )
        WatchlistRecord.objects.create(
            snapshot=snap,
            record_type="entity",
            reference_number="36",
            primary_name="AEROCARIBBEAN AIRLINES",
            search_document=fold_text("AEROCARIBBEAN AIRLINES"),
            raw={
                "ent_num": "36",
                "SDN_Name": "AEROCARIBBEAN AIRLINES",
                "SDN_Type": "Entity",
                "Program": "CUBA",
            },
        )
        response = self.client.get(
            "/v1/compliance/watchlists/ofac_sdn/records/",
            **self.auth,
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["column_kind"], "source")
        self.assertEqual(
            body["columns"],
            ["ent_num", "SDN_Name", "SDN_Type", "Program"],
        )
        self.assertEqual(
            body["records"][0]["data"]["SDN_Name"],
            "AEROCARIBBEAN AIRLINES",
        )

    def test_unknown_official_list_is_404(self):
        response = self.client.get(
            "/v1/compliance/watchlists/not-a-list/records/",
            **self.auth,
        )
        self.assertEqual(response.status_code, 404)

    def test_member_without_compliance_access_is_blocked(self):
        member = User.objects.create_user(
            username="watchlist-member",
            email="watchlist-member@test.com",
            password="x",
        )
        UserProfile.objects.update_or_create(
            user=member,
            defaults={"organization": self.org, "is_active": True},
        )
        token = Token.objects.create(user=member)
        response = self.client.get(
            "/v1/compliance/watchlists/",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(response.status_code, 404)

    def test_member_with_compliance_access_can_read_the_catalog(self):
        member = User.objects.create_user(
            username="watchlist-compliance",
            email="watchlist-compliance@test.com",
            password="x",
        )
        UserProfile.objects.update_or_create(
            user=member,
            defaults={"organization": self.org, "is_active": True},
        )
        role = Role.objects.create(
            organization=self.org,
            name="Compliance lists",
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
            "/v1/compliance/watchlists/",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(response.status_code, 200)

    def test_upload_reads_a_matching_file(self):
        payload = (
            "RFC,RAZON SOCIAL,TIPO PERSONA,SUPUESTO,FECHA DE PRIMERA PUBLICACION\n"
            "AAG090703QT6,APLICA AGUASCALIENTES SA DE CV,M,FIRMES,01/01/2014\n"
        ).encode("cp1252")
        response = self.client.post(
            "/v1/compliance/watchlists/upload/",
            {
                "list": WatchlistListSlug.SAT_69_CANCELADOS,
                "file": SimpleUploadedFile("cancelados.csv", payload, content_type="text/csv"),
            },
            **self.auth,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["record_count"], 1)
        self.assertTrue(
            WatchlistSnapshot.objects.filter(
                list_slug=WatchlistListSlug.SAT_69_CANCELADOS,
                is_current=True,
                record_count=1,
            ).exists()
        )

    def test_upload_rejects_a_file_that_does_not_match(self):
        response = self.client.post(
            "/v1/compliance/watchlists/upload/",
            {
                "list": WatchlistListSlug.SAT_69_CANCELADOS,
                "file": SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain"),
            },
            **self.auth,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "sat-header")
        self.assertFalse(
            WatchlistSnapshot.objects.filter(
                list_slug=WatchlistListSlug.SAT_69_CANCELADOS
            ).exists()
        )

    def test_upload_rejects_a_list_without_a_reader(self):
        response = self.client.post(
            "/v1/compliance/watchlists/upload/",
            {
                "list": WatchlistListSlug.FATF_HIGH,
                "file": SimpleUploadedFile("page.html", b"<html></html>"),
            },
            **self.auth,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "unknown-list")

    def test_upload_returns_the_reader_reason(self):
        response = self.client.post(
            "/v1/compliance/watchlists/upload/",
            {
                "list": WatchlistListSlug.OFAC_SDN,
                "file": SimpleUploadedFile("sdn.xml", b"<not-a-list></not-a-list>"),
            },
            **self.auth,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "no-records")
