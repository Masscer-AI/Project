from __future__ import annotations

import logging

from django.contrib.auth.models import User

from api.compliance.screening.search_tool import (
    SearchWatchlistsParams,
    SearchWatchlistsResult,
    search_watchlists_impl,
)

logger = logging.getLogger(__name__)


def search_watchlists_for_user(
    *,
    user_id: int,
    terms: list[str],
    list_slug: str | None = None,
    record_type: str | None = None,
) -> SearchWatchlistsResult:
    from api.compliance.access import get_pld_organization_for_user

    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return SearchWatchlistsResult(
            terms=[],
            message="Watchlist search is not available.",
        )
    org = get_pld_organization_for_user(user)
    if org is None:
        return SearchWatchlistsResult(
            terms=terms,
            message="Watchlist search is not available for this user.",
        )
    return search_watchlists_impl(
        terms,
        list_slug=list_slug,
        record_type=record_type,
        organization_id=org.id,
    )


def get_tool(
    user_id: int | None = None,
    **kwargs,
) -> dict:
    if user_id is None:
        raise ValueError("search_watchlists requires user_id in tool context")

    actor_id = int(user_id)

    def search_watchlists(
        terms: list[str],
        list_slug: str | None = None,
        record_type: str | None = None,
    ) -> SearchWatchlistsResult:
        return search_watchlists_for_user(
            user_id=actor_id,
            terms=terms,
            list_slug=list_slug,
            record_type=record_type,
        )

    return {
        "name": "search_watchlists",
        "description": (
            "Search official PLD watchlists and this organization's uploaded PLD "
            "lists. Pass one or more terms; all must appear (AND). Use a single RFC "
            "for SAT and RFC columns; use name tokens for ONU and name columns. "
            "Report the list name with each hit. Do not use this for catalog "
            "product lookups (use list_search)."
        ),
        "parameters": SearchWatchlistsParams,
        "function": search_watchlists,
    }
