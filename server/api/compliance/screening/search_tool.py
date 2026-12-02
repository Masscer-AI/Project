from __future__ import annotations

import re

from pydantic import BaseModel, Field

from api.compliance.models import WatchlistListSlug
from api.compliance.watchlists.search import search_watchlist_records
from api.org_lists.pld import (
    is_org_list_slug,
    org_list_id_from_slug,
    org_list_slug,
    search_organization_pld_records,
)
from api.org_lists.schemas import parse_list_config as parse_org_list_config

RFC_RE = re.compile(r"^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$", re.I)
NAME_SEARCH_LISTS = (
    WatchlistListSlug.ONU_CSNU,
    WatchlistListSlug.SAT_69B,
    WatchlistListSlug.SAT_69B_BIS,
)
RFC_SEARCH_LISTS = (
    WatchlistListSlug.SAT_69B,
    WatchlistListSlug.SAT_69B_BIS,
    WatchlistListSlug.SAT_69_FIRMES,
    WatchlistListSlug.SAT_69_NO_LOCALIZADOS,
    WatchlistListSlug.SAT_69_EXIGIBLES,
    WatchlistListSlug.SAT_69_SENTENCIAS,
    WatchlistListSlug.SAT_69_CSD,
    WatchlistListSlug.SAT_69_CANCELADOS,
    WatchlistListSlug.SAT_69_ENTES,
)


class SearchWatchlistsParams(BaseModel):
    terms: list[str] = Field(
        min_length=1,
        description="One or more search terms. Every term must match (AND).",
    )
    list_slug: str | None = Field(
        default=None,
        description="Optional list id, e.g. onu_csnu or sat_69b. Omit to search the default set.",
    )
    record_type: str | None = Field(
        default=None,
        description="Optional: individual or entity.",
    )


class WatchlistHit(BaseModel):
    list_slug: str
    reference_number: str
    primary_name: str
    record_type: str
    listed_on: str = ""
    situation: str = ""
    list_name: str = ""


class SearchWatchlistsResult(BaseModel):
    terms: list[str]
    lists: list[str] = Field(default_factory=list)
    hits: list[WatchlistHit] = Field(default_factory=list)
    truncated: bool = False
    message: str = ""


def _situation(raw) -> str:
    if not isinstance(raw, dict):
        return ""
    for key in (
        "situacion del contribuyente",
        "supuesto",
        "supuesto de cancelacion csd",
    ):
        value = raw.get(key)
        if value:
            return str(value).strip()
    return ""


def _looks_like_rfc(terms: list[str]) -> bool:
    if len(terms) != 1:
        return False
    compact = re.sub(r"\s+", "", terms[0] or "")
    return bool(RFC_RE.match(compact))


def _org_list_hit(row) -> WatchlistHit:
    config = parse_org_list_config(row.organization_list.config)
    data = row.data if isinstance(row.data, dict) else {}
    primary = ""
    for col in config.pld_columns.name:
        value = str(data.get(col) or "").strip()
        if value:
            primary = value
            break
    ref = ""
    for col in config.pld_columns.rfc:
        value = str(data.get(col) or "").strip()
        if value:
            ref = value
            break
    if not primary:
        primary = ref
    if not ref:
        ref = str(row.position)
    return WatchlistHit(
        list_slug=org_list_slug(row.organization_list_id),
        list_name=row.organization_list.name,
        reference_number=ref[:64],
        primary_name=primary,
        record_type="entity",
    )


def search_watchlists_impl(
    terms: list[str],
    *,
    list_slug: str | None = None,
    record_type: str | None = None,
    limit: int = 20,
    organization_id=None,
) -> SearchWatchlistsResult:
    cleaned = [part.strip() for part in terms if part and str(part).strip()]
    if not cleaned:
        return SearchWatchlistsResult(terms=[], message="No search terms.")
    org_list_id = None
    slugs: list[str] = []
    if is_org_list_slug(list_slug):
        org_list_id = org_list_id_from_slug(list_slug)
    elif list_slug:
        slugs = [list_slug]
    elif _looks_like_rfc(cleaned):
        slugs = list(RFC_SEARCH_LISTS)
    else:
        slugs = list(NAME_SEARCH_LISTS)

    hits: list[WatchlistHit] = []
    lists_used: list[str] = []
    truncated = False
    cap = max(1, int(limit or 20))
    kind = "rfc" if _looks_like_rfc(cleaned) else "name"

    if organization_id is not None and (org_list_id or not is_org_list_slug(list_slug)):
        remaining = cap
        org_rows = search_organization_pld_records(
            organization_id=organization_id,
            terms=cleaned,
            kind=kind,
            list_id=org_list_id,
            limit=remaining,
        )
        seen_lists: list[str] = []
        for row in org_rows:
            hits.append(_org_list_hit(row))
            slug = org_list_slug(row.organization_list_id)
            if slug not in seen_lists:
                seen_lists.append(slug)
            if len(hits) >= cap:
                truncated = True
                break
        lists_used.extend(seen_lists)

    if slugs and len(hits) < cap:
        per_list = max(3, cap // max(len(slugs), 1))
        for slug in slugs:
            qs = search_watchlist_records(
                query=cleaned,
                list_slug=slug,
                record_type=record_type,
            )[:per_list]
            lists_used.append(slug)
            for row in qs:
                hits.append(
                    WatchlistHit(
                        list_slug=row.snapshot.list_slug,
                        reference_number=row.reference_number,
                        primary_name=row.primary_name,
                        record_type=row.record_type,
                        listed_on=row.listed_on or "",
                        situation=_situation(row.raw),
                    )
                )
                if len(hits) >= cap:
                    truncated = True
                    break
            if truncated:
                break

    return SearchWatchlistsResult(
        terms=cleaned,
        lists=lists_used,
        hits=hits,
        truncated=truncated,
        message=f"{len(hits)} hit(s).",
    )


def make_search_watchlists_tool(
    log: list | None = None,
    *,
    organization_id=None,
) -> dict:
    def search_watchlists(
        terms: list[str],
        list_slug: str | None = None,
        record_type: str | None = None,
    ) -> SearchWatchlistsResult:
        result = search_watchlists_impl(
            terms,
            list_slug=list_slug,
            record_type=record_type,
            organization_id=organization_id,
        )
        if log is not None:
            log.append(
                {
                    "terms": list(result.terms),
                    "lists": list(result.lists),
                    "hit_count": len(result.hits),
                }
            )
        return result

    return {
        "name": "search_watchlists",
        "description": (
            "Search current official watchlists and this organization's uploaded "
            "PLD lists. Pass one or many terms; all terms must appear (AND). "
            "Use RFC alone for SAT and RFC columns. Use name tokens for ONU "
            "and name columns. Call more than once for alternate spellings (OR). "
            "Never tell the invitee the hit details."
        ),
        "parameters": SearchWatchlistsParams,
        "function": search_watchlists,
    }
