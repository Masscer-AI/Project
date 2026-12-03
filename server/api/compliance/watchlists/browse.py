from __future__ import annotations

from api.compliance.models import (
    WatchlistListSlug,
    WatchlistRecord,
    WatchlistSnapshot,
)
from api.compliance.watchlists.search import search_watchlist_records

_FIELD_COLUMNS = (
    "name",
    "reference",
    "type",
    "listed_on",
    "aliases",
    "nationalities",
    "documents",
)
_SOURCE_MIN_COLUMNS = 4


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = [_text(item) for item in value]
        return "; ".join(part for part in parts if part)
    if isinstance(value, dict):
        parts = [_text(item) for item in value.values()]
        return ", ".join(part for part in parts if part)
    return str(value).strip()


def _source_columns(raw) -> list[str] | None:
    if not isinstance(raw, dict) or len(raw) < _SOURCE_MIN_COLUMNS:
        return None
    if any(isinstance(value, (dict, list)) for value in raw.values()):
        return None
    return [str(key) for key in raw.keys()]


def _field_data(record: WatchlistRecord, extra_keys: list[str]) -> dict[str, str]:
    names = [str(name).strip() for name in (record.names or []) if str(name).strip()]
    aliases = [name for name in names if name != record.primary_name]
    data = {
        "name": record.primary_name or "",
        "reference": record.reference_number or "",
        "type": record.record_type or "",
        "listed_on": record.listed_on or "",
        "aliases": ", ".join(aliases),
        "nationalities": ", ".join(
            str(item).strip() for item in (record.nationalities or []) if str(item).strip()
        ),
        "documents": ", ".join(
            str(item).strip()
            for item in (record.document_numbers or [])
            if str(item).strip()
        ),
    }
    raw = record.raw if isinstance(record.raw, dict) else {}
    for key in extra_keys:
        data[key] = _text(raw.get(key))
    return data


def _source_data(record: WatchlistRecord, columns: list[str]) -> dict[str, str]:
    raw = record.raw if isinstance(record.raw, dict) else {}
    return {column: _text(raw.get(column)) for column in columns}


def watchlist_record_page(
    list_slug: str,
    *,
    page: int,
    page_size: int,
    query: str = "",
) -> dict | None:
    if list_slug not in WatchlistListSlug.values:
        return None
    page = max(1, page)
    page_size = min(200, max(1, page_size))
    snapshot = WatchlistSnapshot.objects.filter(
        list_slug=list_slug, is_current=True
    ).first()
    empty = {
        "list_slug": list_slug,
        "record_count": 0,
        "date_generated": "",
        "columns": [],
        "column_kind": "fields",
        "page": page,
        "page_size": page_size,
        "total": 0,
        "records": [],
    }
    if snapshot is None:
        return empty

    sample = (
        WatchlistRecord.objects.filter(snapshot=snapshot)
        .order_by("reference_number", "id")
        .only("raw")
        .first()
    )
    source_columns = _source_columns(sample.raw if sample else None)
    extra_keys: list[str] = []
    if source_columns is None and sample and isinstance(sample.raw, dict):
        extra_keys = [
            str(key)
            for key, value in sample.raw.items()
            if str(key) not in _FIELD_COLUMNS
            and not isinstance(value, (dict, list))
            and _text(value)
        ]
    columns = source_columns or [*_FIELD_COLUMNS, *extra_keys]

    qs = search_watchlist_records(query=query, list_slug=list_slug).order_by(
        "reference_number", "id"
    )
    total = qs.count()
    start = (page - 1) * page_size
    rows = list(qs[start : start + page_size])
    records = []
    for row in rows:
        data = (
            _source_data(row, columns)
            if source_columns is not None
            else _field_data(row, extra_keys)
        )
        records.append({"id": str(row.id), "data": data})
    return {
        "list_slug": list_slug,
        "record_count": snapshot.record_count,
        "date_generated": snapshot.date_generated or "",
        "columns": columns,
        "column_kind": "source" if source_columns is not None else "fields",
        "page": page,
        "page_size": page_size,
        "total": total,
        "records": records,
    }
