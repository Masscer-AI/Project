from __future__ import annotations

import io
import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from api.authenticate.models import Organization, Role, RoleAssignment, Token, UserProfile
from api.compliance.watchlists.normalize import fold_text
from api.consumption.models import Currency
from api.messaging.models import Conversation, MessageAttachment
from api.org_lists.models import OrganizationList, OrganizationListRecord
from api.org_lists.parse import build_config_from_table, parse_tabular_upload
from api.org_lists.persist import replace_list_records
from api.org_lists.tasks import process_organization_list_import
from api.org_lists.views import (
    LIST_FROM_ATTACHMENT_ID_KEY,
    LIST_FROM_ATTACHMENT_ORG_KEY,
)


class ParseCsvTests(SimpleTestCase):
    def test_parse_csv_and_config(self):
        raw = b"id,name,price\n1,Widget,10\n2,,20\n"
        parsed = parse_tabular_upload(raw, filename="products.csv", content_type="text/csv")
        self.assertEqual(parsed["headers"], ["id", "name", "price"])
        self.assertEqual(len(parsed["rows"]), 2)
        self.assertEqual(parsed["rows"][0]["name"], "Widget")
        config = build_config_from_table(parsed["headers"], parsed["rows"])
        by_name = {c["name"]: c for c in config["columns"]}
        self.assertEqual(by_name["name"]["examples"], ["Widget"])
        self.assertTrue(by_name["name"]["can_be_empty"])
        self.assertFalse(by_name["id"]["can_be_empty"])

    def test_skips_preamble_and_trailing_empty_header_columns(self):
        raw = (
            b"Informacion actualizada al 31 de julio de 2026,,,,,,,,\n"
            b"Listado completo de contribuyentes (Articulo 69-B del CFF),,,,,,,,\n"
            b"No,RFC,Nombre,Situacion,Numero y fecha,Publicacion,,,,\n"
            b"1,AAA080808H,ASESORES EN,Sentencia favorable,500-05-2018,6/1/2018,,,,\n"
            b"2,AAA091018A,AQUERIS AC,Desvirtuado,500-05-2016,1/1/2017,,,,\n"
        )

        parsed = parse_tabular_upload(
            raw,
            filename="sat-69b.csv",
            content_type="text/csv",
        )

        self.assertEqual(
            parsed["headers"],
            ["No", "RFC", "Nombre", "Situacion", "Numero y fecha", "Publicacion"],
        )
        self.assertEqual(len(parsed["rows"]), 2)
        self.assertEqual(parsed["rows"][0]["RFC"], "AAA080808H")
        self.assertEqual(parsed["rows"][1]["Situacion"], "Desvirtuado")

    def test_skips_leading_empty_columns_before_table(self):
        raw = b",,RFC,Nombre\n,,AAA080808H,ASESORES EN\n"

        parsed = parse_tabular_upload(
            raw,
            filename="offset.csv",
            content_type="text/csv",
        )

        self.assertEqual(parsed["headers"], ["RFC", "Nombre"])
        self.assertEqual(parsed["rows"], [{"RFC": "AAA080808H", "Nombre": "ASESORES EN"}])


class PersistTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        self.owner = User.objects.create_user(username="list-owner", password="x")
        self.org = Organization.objects.create(name="List Org", owner=self.owner)
        self.org_list = OrganizationList.objects.create(
            organization=self.org,
            name="Test",
            uploaded_by=self.owner,
            original_filename="t.csv",
        )
        self.org_list.file.save(
            "t.csv",
            SimpleUploadedFile("t.csv", b"a,b\n1,2\n3,4\n", content_type="text/csv"),
        )

    def test_replace_list_records(self):
        parsed = parse_tabular_upload(
            b"a,b\n1,2\n3,4\n", filename="t.csv", content_type="text/csv"
        )
        count = replace_list_records(self.org_list, parsed=parsed)
        self.assertEqual(count, 2)
        self.org_list.refresh_from_db()
        self.assertEqual(self.org_list.record_count, 2)
        self.assertEqual(
            self.org_list.import_status, OrganizationList.ImportStatus.SUCCEEDED
        )
        rec = OrganizationListRecord.objects.get(organization_list=self.org_list, position=1)
        self.assertIn(fold_text("1"), rec.search_document)
        replace_list_records(
            self.org_list,
            parsed=parse_tabular_upload(
                b"x,y\n9,8\n", filename="t.csv", content_type="text/csv"
            ),
        )
        self.assertEqual(
            OrganizationListRecord.objects.filter(organization_list=self.org_list).count(),
            1,
        )


class OrgListsApiTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        self.client = Client()
        self.owner = User.objects.create_user(username="ol-owner", password="x")
        self.member = User.objects.create_user(username="ol-member", password="x")
        self.outsider = User.objects.create_user(username="ol-outsider", password="x")
        self.org = Organization.objects.create(name="OL Org", owner=self.owner)
        UserProfile.objects.update_or_create(
            user=self.member,
            defaults={"organization": self.org, "is_active": True},
        )
        self.role = Role.objects.create(
            organization=self.org,
            name="KB",
            enabled=True,
            capabilities=["train-agents"],
        )
        RoleAssignment.objects.create(
            user=self.member,
            organization=self.org,
            role=self.role,
            from_date=timezone.now().date(),
        )
        self.owner_token = Token.objects.create(user=self.owner, token_type="permanent")
        self.member_token = Token.objects.create(user=self.member, token_type="permanent")
        self.outsider_token = Token.objects.create(
            user=self.outsider, token_type="permanent"
        )

    def _auth(self, token: Token):
        return {"HTTP_AUTHORIZATION": f"Token {token.key}"}

    @patch("api.org_lists.views.process_organization_list_import.delay")
    def test_owner_can_create_list(self, mock_delay):
        csv_file = SimpleUploadedFile(
            "items.csv", b"id,name\n1,Alpha\n", content_type="text/csv"
        )
        resp = self.client.post(
            f"/v1/org-lists/organizations/{self.org.id}/lists/",
            data={"name": "Items", "description": "Demo", "file": csv_file},
            **_auth(self.owner_token),
        )
        self.assertEqual(resp.status_code, 202)
        body = resp.json()
        self.assertEqual(body["list"]["name"], "Items")
        mock_delay.assert_called_once()

    def test_outsider_forbidden(self):
        resp = self.client.get(
            f"/v1/org-lists/organizations/{self.org.id}/lists/",
            **_auth(self.outsider_token),
        )
        self.assertEqual(resp.status_code, 403)

    def test_member_without_train_agents_forbidden(self):
        self.role.capabilities = []
        self.role.save()
        resp = self.client.get(
            f"/v1/org-lists/organizations/{self.org.id}/lists/",
            **_auth(self.member_token),
        )
        self.assertEqual(resp.status_code, 403)

    def _csv_attachment(self, *, name: str = "items.csv") -> MessageAttachment:
        conversation = Conversation.objects.create(user=self.owner, organization=self.org)
        return MessageAttachment.objects.create(
            conversation=conversation,
            user=self.owner,
            kind="file",
            content_type="text/csv",
            metadata={"name": name},
            file=SimpleUploadedFile(
                name, b"id,name\n1,Alpha\n", content_type="text/csv"
            ),
        )

    def _post_from_attachment(self, attachment_id, *, name: str | None = None, token=None):
        body: dict = {"attachment_id": str(attachment_id)}
        if name is not None:
            body["name"] = name
        return self.client.post(
            f"/v1/org-lists/organizations/{self.org.id}/lists/from-attachment/",
            data=json.dumps(body),
            content_type="application/json",
            **self._auth(token or self.owner_token),
        )

    @patch("api.org_lists.views.process_organization_list_import.delay")
    def test_owner_saves_csv_attachment_as_list(self, mock_delay):
        att = self._csv_attachment()
        resp = self._post_from_attachment(att.id, name="Items")
        self.assertEqual(resp.status_code, 202)
        body = resp.json()
        self.assertEqual(body["list"]["name"], "Items")
        self.assertEqual(body["list"]["original_filename"], "items.csv")
        self.assertFalse(body["already_saved"])
        mock_delay.assert_called_once()
        att.refresh_from_db()
        self.assertEqual(att.metadata[LIST_FROM_ATTACHMENT_ID_KEY], body["list"]["id"])
        self.assertEqual(
            att.metadata[LIST_FROM_ATTACHMENT_ORG_KEY], str(self.org.id)
        )

        again = self._post_from_attachment(att.id, name="Items again")
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["already_saved"])
        self.assertEqual(again.json()["list"]["id"], body["list"]["id"])
        self.assertEqual(
            OrganizationList.objects.filter(organization=self.org).count(), 1
        )
        mock_delay.assert_called_once()

    @patch("api.org_lists.views.process_organization_list_import.delay")
    def test_attachment_list_name_defaults_to_filename(self, mock_delay):
        att = self._csv_attachment(name="sdn ofac.csv")
        resp = self._post_from_attachment(att.id)
        self.assertEqual(resp.status_code, 202)
        self.assertEqual(resp.json()["list"]["name"], "sdn ofac")
        mock_delay.assert_called_once()

    @patch("api.org_lists.views.process_organization_list_import.delay")
    def test_non_tabular_attachment_is_rejected(self, mock_delay):
        conversation = Conversation.objects.create(user=self.owner, organization=self.org)
        att = MessageAttachment.objects.create(
            conversation=conversation,
            user=self.owner,
            kind="file",
            content_type="application/pdf",
            metadata={"name": "note.pdf"},
            file=SimpleUploadedFile(
                "note.pdf", b"%PDF-1.4", content_type="application/pdf"
            ),
        )
        resp = self._post_from_attachment(att.id, name="Note")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(OrganizationList.objects.count(), 0)
        mock_delay.assert_not_called()

    def test_member_without_train_agents_cannot_save_attachment_as_list(self):
        self.role.capabilities = []
        self.role.save()
        att = self._csv_attachment()
        resp = self._post_from_attachment(att.id, name="Items", token=self.member_token)
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(OrganizationList.objects.count(), 0)

    @patch("api.org_lists.views.process_organization_list_import.delay")
    def test_deleting_list_clears_attachment_link(self, mock_delay):
        att = self._csv_attachment()
        created = self._post_from_attachment(att.id, name="Items")
        list_id = created.json()["list"]["id"]
        deleted = self.client.delete(
            f"/v1/org-lists/organizations/{self.org.id}/lists/{list_id}/",
            **self._auth(self.owner_token),
        )
        self.assertEqual(deleted.status_code, 200)
        att.refresh_from_db()
        self.assertNotIn(LIST_FROM_ATTACHMENT_ID_KEY, att.metadata)
        mock_delay.assert_called_once()


class OrgListRecordsApiTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        self.client = Client()
        self.owner = User.objects.create_user(username="ol-rec-owner", password="x")
        self.org = Organization.objects.create(name="OL Rec Org", owner=self.owner)
        self.owner_token = Token.objects.create(user=self.owner, token_type="permanent")
        self.org_list = OrganizationList.objects.create(
            organization=self.org,
            name="People",
            import_status=OrganizationList.ImportStatus.SUCCEEDED,
            record_count=2,
        )
        OrganizationListRecord.objects.create(
            organization_list=self.org_list,
            position=1,
            data={"rfc": "AAA080808H", "name": "Alpha"},
            search_document="aaa080808h alpha",
        )
        OrganizationListRecord.objects.create(
            organization_list=self.org_list,
            position=2,
            data={"rfc": "BBB090909X", "name": "Beta"},
            search_document="bbb090909x beta",
        )

    def test_records_filter_by_q(self):
        resp = self.client.get(
            f"/v1/org-lists/organizations/{self.org.id}/lists/{self.org_list.id}/records/",
            {"q": "alpha"},
            HTTP_AUTHORIZATION=f"Token {self.owner_token.key}",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["total"], 1)
        self.assertEqual(body["records"][0]["data"]["name"], "Alpha")


class ImportTaskTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        self.owner = User.objects.create_user(username="task-owner", password="x")
        self.org = Organization.objects.create(name="Task Org", owner=self.owner)
        self.org_list = OrganizationList.objects.create(
            organization=self.org,
            name="Import me",
            uploaded_by=self.owner,
            original_filename="data.csv",
        )
        self.org_list.file.save(
            "data.csv",
            SimpleUploadedFile(
                "data.csv",
                b"sku,title\nA1,First\n",
                content_type="text/csv",
            ),
        )

    def test_process_import_succeeds(self):
        result = process_organization_list_import(str(self.org_list.id))
        self.assertEqual(result["status"], "succeeded")
        self.org_list.refresh_from_db()
        self.assertEqual(self.org_list.import_status, OrganizationList.ImportStatus.SUCCEEDED)
        self.assertEqual(self.org_list.record_count, 1)


class OrgListSearchTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        self.owner = User.objects.create_user(username="search-owner", password="x")
        self.org_a = Organization.objects.create(name="Org A", owner=self.owner)
        self.org_b = Organization.objects.create(name="Org B", owner=self.owner)
        self.list_a = OrganizationList.objects.create(
            organization=self.org_a,
            name="Products",
            import_status=OrganizationList.ImportStatus.SUCCEEDED,
            record_count=1,
        )
        self.list_pending = OrganizationList.objects.create(
            organization=self.org_a,
            name="Pending",
            import_status=OrganizationList.ImportStatus.PENDING,
        )
        OrganizationListRecord.objects.create(
            organization_list=self.list_a,
            position=1,
            data={"sku": "ABC", "name": "Alpha Widget"},
            search_document="abc alpha widget",
        )
        self.list_b = OrganizationList.objects.create(
            organization=self.org_b,
            name="Other",
            import_status=OrganizationList.ImportStatus.SUCCEEDED,
            record_count=1,
        )
        OrganizationListRecord.objects.create(
            organization_list=self.list_b,
            position=1,
            data={"sku": "ABC", "name": "Other org"},
            search_document="abc other org",
        )

    def test_and_search_finds_row(self):
        from api.org_lists.search import search_organization_list_records

        rows, tokens, truncated = search_organization_list_records(
            organization_id=self.org_a.id,
            terms=["alpha"],
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].data["name"], "Alpha Widget")
        self.assertFalse(truncated)

    def test_search_scoped_to_list_id(self):
        from api.org_lists.search import search_organization_list_records

        rows, _, _ = search_organization_list_records(
            organization_id=self.org_a.id,
            terms=["abc"],
            list_id=str(self.list_a.id),
        )
        self.assertEqual(len(rows), 1)

    def test_search_excludes_other_org(self):
        from api.org_lists.search import search_organization_list_records

        rows, _, _ = search_organization_list_records(
            organization_id=self.org_a.id,
            terms=["other"],
        )
        self.assertEqual(len(rows), 0)

    def test_search_excludes_non_succeeded_lists(self):
        from api.org_lists.search import search_organization_list_records

        OrganizationListRecord.objects.create(
            organization_list=self.list_pending,
            position=1,
            data={"x": "secret"},
            search_document="secret",
        )
        rows, _, _ = search_organization_list_records(
            organization_id=self.org_a.id,
            terms=["secret"],
        )
        self.assertEqual(len(rows), 0)


class ListSearchToolTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        self.owner = User.objects.create_user(username="tool-search-owner", password="x")
        self.org = Organization.objects.create(name="Tool Org", owner=self.owner)
        self.org_list = OrganizationList.objects.create(
            organization=self.org,
            name="Cat",
            import_status=OrganizationList.ImportStatus.SUCCEEDED,
        )
        OrganizationListRecord.objects.create(
            organization_list=self.org_list,
            position=1,
            data={"name": "Blue Chair"},
            search_document="blue chair",
        )

    def test_list_search_impl_returns_hits(self):
        from api.ai_layers.tools.list_search import list_search_impl

        result = list_search_impl(
            organization_id=self.org.id,
            terms=["blue"],
        )
        self.assertEqual(len(result.hits), 1)
        self.assertEqual(result.hits[0].data.get("name"), "Blue Chair")

    def test_list_organization_lists_impl(self):
        import json

        from api.ai_layers.tools.list_organization_lists import _list_impl

        payload = _list_impl(organization_id=self.org.id)
        data = json.loads(payload)
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["lists"][0]["name"], "Cat")

    def test_read_list_impl_returns_rows(self):
        from api.ai_layers.tools.read_list import read_list_impl

        result = read_list_impl(
            organization_id=self.org.id,
            list_id=str(self.org_list.id),
        )
        self.assertEqual(result.total, 1)
        self.assertEqual(len(result.rows), 1)
        self.assertEqual(result.rows[0].data.get("name"), "Blue Chair")

    def test_read_list_impl_unknown_list(self):
        from api.ai_layers.tools.read_list import read_list_impl

        result = read_list_impl(
            organization_id=self.org.id,
            list_id="00000000-0000-0000-0000-000000000000",
        )
        self.assertEqual(result.total, 0)
        self.assertIn("not found", result.message.lower())


class OrgListPldTests(TestCase):
    def setUp(self):
        Currency.objects.get_or_create(name="Compute Unit", defaults={"one_usd_is": 1000})
        self.client = Client()
        self.owner = User.objects.create_user(username="pld-list-owner", password="x")
        self.org = Organization.objects.create(
            name="PLD List Org", owner=self.owner, pld_access_enabled=True
        )
        self.other = Organization.objects.create(
            name="Other PLD Org", owner=self.owner, pld_access_enabled=True
        )
        self.owner_token = Token.objects.create(user=self.owner, token_type="permanent")
        self.org_list = OrganizationList.objects.create(
            organization=self.org,
            name="Internos",
            import_status=OrganizationList.ImportStatus.SUCCEEDED,
        )

    def _auth(self):
        return {"HTTP_AUTHORIZATION": f"Token {self.owner_token.key}"}

    def _seed_rows(self, *, is_for_pld=True):
        from api.org_lists.schemas import OrganizationListConfig, PldColumns, ColumnConfig

        self.org_list.config = OrganizationListConfig(
            columns=[
                ColumnConfig(name="rfc", examples=["AAA080808HL8"]),
                ColumnConfig(name="nombre", examples=["Alpha SA"]),
                ColumnConfig(name="ciudad", examples=["Monterrey"]),
            ],
            is_for_pld=is_for_pld,
            pld_columns=PldColumns(name=["nombre"], rfc=["rfc"]),
        ).model_dump()
        self.org_list.save(update_fields=["config"])
        OrganizationListRecord.objects.filter(organization_list=self.org_list).delete()
        OrganizationListRecord.objects.create(
            organization_list=self.org_list,
            position=1,
            data={
                "rfc": "AAA080808HL8",
                "nombre": "Alpha SA",
                "ciudad": "Monterrey",
            },
            search_document="aaa080808hl8 alpha sa monterrey",
            pld_name_document="alpha sa",
            pld_rfc_document="aaa080808hl8",
        )

    def test_rfc_search_hits_marked_list_for_org_only(self):
        from api.compliance.screening.search_tool import search_watchlists_impl

        self._seed_rows()
        found = search_watchlists_impl(
            ["AAA080808HL8"],
            organization_id=self.org.id,
        )
        slugs = [hit.list_slug for hit in found.hits]
        self.assertTrue(any(slug.startswith("org_list:") for slug in slugs))
        missed = search_watchlists_impl(
            ["AAA080808HL8"],
            organization_id=self.other.id,
        )
        self.assertFalse(
            any(hit.list_slug.startswith("org_list:") for hit in missed.hits)
        )

    def test_unmarked_list_is_skipped(self):
        from api.compliance.screening.search_tool import search_watchlists_impl

        self._seed_rows(is_for_pld=False)
        found = search_watchlists_impl(
            ["AAA080808HL8"],
            organization_id=self.org.id,
        )
        self.assertFalse(
            any(hit.list_slug.startswith("org_list:") for hit in found.hits)
        )

    def test_name_search_skips_untagged_column(self):
        from api.org_lists.pld import search_organization_pld_records

        self._seed_rows()
        rows = search_organization_pld_records(
            organization_id=self.org.id,
            terms=["monterrey"],
            kind="name",
        )
        self.assertEqual(len(rows), 0)
        rows = search_organization_pld_records(
            organization_id=self.org.id,
            terms=["alpha"],
            kind="name",
        )
        self.assertEqual(len(rows), 1)

    def test_patch_rejects_pld_when_org_disabled(self):
        self.org.pld_access_enabled = False
        self.org.save(update_fields=["pld_access_enabled"])
        self._seed_rows(is_for_pld=False)
        resp = self.client.patch(
            f"/v1/org-lists/organizations/{self.org.id}/lists/{self.org_list.id}/",
            data='{"is_for_pld": true, "pld_columns": {"name": ["nombre"], "rfc": ["rfc"]}}',
            content_type="application/json",
            **self._auth(),
        )
        self.assertEqual(resp.status_code, 400)

    def test_suggestion_tags_rfc_without_model(self):
        from api.org_lists.suggest import suggest_pld_columns

        self._seed_rows(is_for_pld=False)
        with patch("api.org_lists.suggest._suggest_name_columns") as mock_names:
            mock_names.return_value = ["nombre"]
            result = suggest_pld_columns(self.org_list, billing_user_id=self.owner.id)
        self.assertEqual(result["pld_columns"]["rfc"], ["rfc"])
        mock_names.assert_called_once()

    def test_suggestion_rfc_only_skips_model_when_no_name_candidates(self):
        from api.org_lists.schemas import ColumnConfig, OrganizationListConfig
        from api.org_lists.suggest import suggest_pld_columns

        self.org_list.config = OrganizationListConfig(
            columns=[ColumnConfig(name="rfc", examples=["AAA080808HL8"])],
        ).model_dump()
        self.org_list.save(update_fields=["config"])
        with patch("api.org_lists.suggest._suggest_name_columns") as mock_names:
            result = suggest_pld_columns(self.org_list)
        self.assertEqual(result["pld_columns"]["rfc"], ["rfc"])
        mock_names.assert_not_called()

    def test_screening_merges_uploaded_hit_and_escalates(self):
        from api.compliance.screening.agents import _merge_org_list_hits
        from api.compliance.screening.schemas import ScreeningResult

        output = ScreeningResult(verdict="clear", summary="ok", hits=[])
        _merge_org_list_hits(
            output,
            [
                {
                    "list_slug": f"org_list:{self.org_list.id}",
                    "list_name": "Internos",
                    "reference_number": "AAA080808HL8",
                    "primary_name": "Alpha SA",
                }
            ],
        )
        self.assertEqual(output.verdict, "escalate")
        self.assertEqual(output.hits[0].strength, "exact")

    def test_reimport_keeps_pld_columns(self):
        from api.org_lists.persist import replace_list_records
        from api.org_lists.parse import parse_tabular_upload
        from api.org_lists.schemas import ColumnConfig, OrganizationListConfig, PldColumns

        self.org_list.config = OrganizationListConfig(
            columns=[
                ColumnConfig(name="rfc"),
                ColumnConfig(name="nombre"),
            ],
            is_for_pld=True,
            pld_columns=PldColumns(name=["nombre"], rfc=["rfc"]),
        ).model_dump()
        self.org_list.save(update_fields=["config"])
        parsed = parse_tabular_upload(
            b"rfc,nombre,ciudad\nAAA080808HL8,Alpha SA,Monterrey\n",
            filename="t.csv",
            content_type="text/csv",
        )
        replace_list_records(self.org_list, parsed=parsed)
        self.org_list.refresh_from_db()
        self.assertTrue(self.org_list.config["is_for_pld"])
        self.assertEqual(self.org_list.config["pld_columns"]["rfc"], ["rfc"])
        rec = OrganizationListRecord.objects.get(organization_list=self.org_list)
        self.assertIn("aaa080808hl8", rec.pld_rfc_document)
        self.assertNotIn("monterrey", rec.pld_name_document)

    def test_chat_tool_refuses_without_pld_access(self):
        from api.ai_layers.tools.search_watchlists import search_watchlists_for_user

        self.org.pld_access_enabled = False
        self.org.save(update_fields=["pld_access_enabled"])
        result = search_watchlists_for_user(
            user_id=self.owner.id,
            terms=["AAA080808HL8"],
        )
        self.assertIn("not available", result.message.lower())
        self.assertEqual(result.hits, [])
