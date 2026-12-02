from __future__ import annotations

import logging

from django.db import transaction

from api.compliance.watchlists.normalize import build_search_document
from api.org_lists.models import OrganizationList, OrganizationListRecord
from api.org_lists.parse import build_config_from_table
from api.org_lists.pld import merge_pld_into_imported_config, pld_documents_for_row
from api.org_lists.schemas import parse_list_config, validate_list_config_for_storage

logger = logging.getLogger(__name__)


def _search_document_for_row(data: dict[str, str]) -> str:
    return build_search_document(list(data.values()))


@transaction.atomic
def replace_list_records(
    org_list: OrganizationList,
    *,
    parsed: dict,
    config: dict | None = None,
) -> int:
    headers = parsed["headers"]
    rows = parsed["rows"]
    sheet_name = parsed.get("sheet_name")
    previous_config = org_list.config
    if config is None:
        config = merge_pld_into_imported_config(
            previous_config,
            build_config_from_table(headers, rows),
        )
    else:
        config = validate_list_config_for_storage(config)
    if sheet_name:
        parsed_config = parse_list_config(config)
        parsed_config.sheet_name = sheet_name
        config = parsed_config.model_dump()

    parsed_config = parse_list_config(config)
    OrganizationListRecord.objects.filter(organization_list=org_list).delete()

    batch: list[OrganizationListRecord] = []
    count = 0
    for idx, row in enumerate(rows, start=1):
        name_doc, rfc_doc = pld_documents_for_row(row, parsed_config)
        batch.append(
            OrganizationListRecord(
                organization_list=org_list,
                position=idx,
                data=row,
                search_document=_search_document_for_row(row),
                pld_name_document=name_doc,
                pld_rfc_document=rfc_doc,
            )
        )
        if len(batch) >= 500:
            OrganizationListRecord.objects.bulk_create(batch, batch_size=500)
            count += len(batch)
            batch = []
    if batch:
        OrganizationListRecord.objects.bulk_create(batch, batch_size=500)
        count += len(batch)

    org_list.config = config
    org_list.record_count = count
    org_list.import_status = OrganizationList.ImportStatus.SUCCEEDED
    org_list.import_error = ""
    org_list.save(
        update_fields=[
            "config",
            "record_count",
            "import_status",
            "import_error",
            "updated_at",
        ]
    )
    logger.info(
        "Organization list %s import succeeded (%s records)",
        org_list.id,
        count,
    )
    return count


def mark_list_import_failed(org_list: OrganizationList, error: str) -> None:
    org_list.import_status = OrganizationList.ImportStatus.FAILED
    org_list.import_error = (error or "Import failed.")[:4000]
    org_list.save(update_fields=["import_status", "import_error", "updated_at"])
