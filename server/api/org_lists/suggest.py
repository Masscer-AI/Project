from __future__ import annotations

import logging
import os
from typing import Any

from pydantic import BaseModel, Field

from api.org_lists.pld import column_looks_like_rfc
from api.privacy.gate import responses_create
from api.org_lists.schemas import parse_list_config

logger = logging.getLogger(__name__)

SUGGEST_MODEL_SLUG = "gpt-5.6-luna"


class _NameColumnsOut(BaseModel):
    name_columns: list[str] = Field(
        default_factory=list,
        description=(
            "Headers that identify a person or company. "
            "Leave out cities, notes, dates, amounts, RFC, and ids."
        ),
    )


def _rfc_columns(config) -> list[str]:
    return [
        col.name
        for col in config.columns
        if column_looks_like_rfc(col.examples)
    ]


def _name_candidates(config, rfc_cols: list[str]) -> list[dict]:
    rfc_set = set(rfc_cols)
    rows = []
    for col in config.columns:
        if col.name in rfc_set:
            continue
        rows.append(
            {
                "name": col.name,
                "examples": list(col.examples or [])[:5],
            }
        )
    return rows


def _suggest_name_columns(
    candidates: list[dict],
    *,
    billing_user_id: int | None,
    organization_id,
) -> list[str]:
    if not candidates:
        return []
    from api.consumption.actions import register_llm_interaction
    from api.utils.openai_functions import (
        _extract_json_from_text,
        _extract_output_text,
        _response_text_format_from_pydantic,
    )
    from openai import OpenAI

    allowed = {row["name"] for row in candidates}
    instructions = (
        "You pick spreadsheet columns that hold a person or company name "
        "for Mexican PLD list screening. Return JSON matching the schema. "
        "Only use headers from the input. Never pick RFC, CURP, city, "
        "address, date, amount, notes, or status columns."
    )
    lines = ["Columns:"]
    for row in candidates:
        examples = ", ".join(row["examples"]) or "(empty)"
        lines.append(f"- {row['name']}: {examples}")
    from api.privacy.scope import using_privacy_organization

    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
    with using_privacy_organization(organization_id):
        completion = responses_create(
            client,
            model=SUGGEST_MODEL_SLUG,
            instructions=instructions,
            input="\n".join(lines),
            text={"format": _response_text_format_from_pydantic(_NameColumnsOut)},
            max_output_tokens=400,
        )
    usage = getattr(completion, "usage", None)
    prompt_tokens = int(getattr(usage, "input_tokens", 0) or 0) if usage else 0
    completion_tokens = int(getattr(usage, "output_tokens", 0) or 0) if usage else 0
    if billing_user_id and (prompt_tokens or completion_tokens):
        register_llm_interaction(
            int(billing_user_id),
            prompt_tokens,
            completion_tokens,
            SUGGEST_MODEL_SLUG,
            organization_id=organization_id,
        )
    parsed = _NameColumnsOut.model_validate(
        _extract_json_from_text(_extract_output_text(completion))
    )
    seen: set[str] = set()
    names: list[str] = []
    for name in parsed.name_columns:
        text = str(name or "").strip()
        if text not in allowed or text in seen:
            continue
        seen.add(text)
        names.append(text)
    return names


def suggest_pld_columns(
    org_list,
    *,
    billing_user_id: int | None = None,
) -> dict[str, Any]:
    config = parse_list_config(org_list.config)
    rfc_cols = _rfc_columns(config)
    candidates = _name_candidates(config, rfc_cols)
    name_cols: list[str] = []
    if candidates:
        try:
            name_cols = _suggest_name_columns(
                candidates,
                billing_user_id=billing_user_id,
                organization_id=org_list.organization_id,
            )
        except Exception:
            logger.exception(
                "PLD column suggestion model failed for list %s",
                org_list.id,
            )
    return {
        "pld_columns": {
            "name": name_cols,
            "rfc": rfc_cols,
        }
    }
