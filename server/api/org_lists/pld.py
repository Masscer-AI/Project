from __future__ import annotations

import re

from api.compliance.watchlists.normalize import build_search_document
from api.compliance.watchlists.search import search_terms
from api.org_lists.models import OrganizationList, OrganizationListRecord
from api.org_lists.schemas import OrganizationListConfig, PldColumns, parse_list_config

ORG_LIST_SLUG_PREFIX = "org_list:"
RFC_RE = re.compile(r"^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$", re.I)


def org_list_slug(list_id) -> str:
    return f"{ORG_LIST_SLUG_PREFIX}{list_id}"


def is_org_list_slug(slug: str | None) -> bool:
    return bool(slug) and str(slug).startswith(ORG_LIST_SLUG_PREFIX)


def org_list_id_from_slug(slug: str) -> str:
    return str(slug)[len(ORG_LIST_SLUG_PREFIX) :]


def looks_like_rfc_value(value: str | None) -> bool:
    compact = re.sub(r"\s+", "", str(value or ""))
    return bool(RFC_RE.match(compact))


def column_looks_like_rfc(examples: list[str] | None) -> bool:
    samples = [str(item).strip() for item in (examples or []) if str(item).strip()]
    if not samples:
        return False
    matched = sum(1 for item in samples if looks_like_rfc_value(item))
    return matched * 2 >= len(samples)


def pld_documents_for_row(
    data: dict,
    config: OrganizationListConfig,
) -> tuple[str, str]:
    row = data if isinstance(data, dict) else {}
    name_parts = [str(row.get(col) or "") for col in config.pld_columns.name]
    rfc_parts = [str(row.get(col) or "") for col in config.pld_columns.rfc]
    return build_search_document(name_parts), build_search_document(rfc_parts)


def merge_pld_into_imported_config(
    existing,
    imported: dict,
) -> dict:
    previous = parse_list_config(existing)
    next_config = parse_list_config(imported)
    known = {col.name for col in next_config.columns}
    next_config.pld_columns = PldColumns(
        name=[name for name in previous.pld_columns.name if name in known],
        rfc=[name for name in previous.pld_columns.rfc if name in known],
    )
    next_config.is_for_pld = bool(
        previous.is_for_pld
        and (next_config.pld_columns.name or next_config.pld_columns.rfc)
    )
    return next_config.model_dump()


def rebuild_pld_documents(org_list: OrganizationList) -> int:
    config = parse_list_config(org_list.config)
    records = list(OrganizationListRecord.objects.filter(organization_list=org_list))
    for record in records:
        name_doc, rfc_doc = pld_documents_for_row(record.data or {}, config)
        record.pld_name_document = name_doc
        record.pld_rfc_document = rfc_doc
    if records:
        OrganizationListRecord.objects.bulk_update(
            records,
            ["pld_name_document", "pld_rfc_document"],
            batch_size=500,
        )
    return len(records)


def pld_list_catalog(organization_id) -> list[dict]:
    qs = OrganizationList.objects.filter(
        organization_id=organization_id,
        import_status=OrganizationList.ImportStatus.SUCCEEDED,
        config__is_for_pld=True,
    ).order_by("name")
    rows = []
    for org_list in qs:
        config = parse_list_config(org_list.config)
        rows.append(
            {
                "list_slug": org_list_slug(org_list.id),
                "name": org_list.name,
                "name_columns": list(config.pld_columns.name),
                "rfc_columns": list(config.pld_columns.rfc),
            }
        )
    return rows


def search_organization_pld_records(
    *,
    organization_id,
    terms: list[str] | str | None,
    kind: str,
    list_id: str | None = None,
    limit: int = 20,
) -> list[OrganizationListRecord]:
    field = "pld_rfc_document" if kind == "rfc" else "pld_name_document"
    qs = OrganizationListRecord.objects.filter(
        organization_list__organization_id=organization_id,
        organization_list__import_status=OrganizationList.ImportStatus.SUCCEEDED,
        organization_list__config__is_for_pld=True,
    ).select_related("organization_list")
    if list_id:
        qs = qs.filter(organization_list_id=list_id)
    tokens = search_terms(terms)
    if not tokens:
        return []
    for token in tokens:
        qs = qs.filter(**{f"{field}__contains": token})
    cap = max(1, min(int(limit or 20), 50))
    return list(qs.order_by("organization_list__name", "position")[:cap])
