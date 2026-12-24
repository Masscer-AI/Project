from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from pydantic import BaseModel, Field

_DIGITS_RE = re.compile(r"[^\d]")
_NAME_RE = re.compile(
    r"^(?:"
    r"legal_name|constitution_date|nationality|rfc|economic_activity|phone|email|"
    r"given_names|surnames|date_of_birth|country_of_birth|curp|"
    r"address\.(?:street|exterior_number|interior_number|neighborhood|"
    r"municipality|city|state|postal_code|country)|"
    r"identification\.(?:document_type|issuing_authority|document_number)|"
    r"representative\.(?:given_names|surnames|date_of_birth|rfc|curp|"
    r"identification\.(?:document_type|issuing_authority|document_number))|"
    r"controller\.(?:name|rfc|ownership_percentage|email|reason)|"
    r"controllers\.\d+\.(?:name|rfc|ownership_percentage|email|reason)"
    r")$"
)

_ENTITY_FIELDS = frozenset(
    {
        "legal_name",
        "constitution_date",
        "nationality",
        "rfc",
        "economic_activity",
        "phone",
        "email",
        "given_names",
        "surnames",
        "date_of_birth",
        "country_of_birth",
        "curp",
    }
)
_ADDRESS_PREFIX = "address."
_REPRESENTATIVE_PREFIX = "representative."
_IDENTIFICATION_PREFIX = "identification."
_CONTROLLER_PREFIXES = ("controller.", "controllers.")
KIND_SCOPES = {
    "acta_constitutiva": "entity",
    "constancia_fiscal": "entity",
    "comprobante_domicilio": "address",
    "id_representante": "representative",
    "curp_representante": "representative",
    "poder": "representative",
    "official_id": "identification",
    "curp": "identification",
    "acta_nacimiento": "identification",
    "id_controlador": "controller",
}


def _field_in_scope(name: str, scope: str | None) -> bool:
    if not scope:
        return True
    if scope == "entity":
        return name in _ENTITY_FIELDS
    if scope == "address":
        return name.startswith(_ADDRESS_PREFIX)
    if scope == "representative":
        return name.startswith(_REPRESENTATIVE_PREFIX)
    if scope == "identification":
        return name.startswith(_IDENTIFICATION_PREFIX) or name in {
            "given_names",
            "surnames",
            "date_of_birth",
            "curp",
        }
    if scope == "controller":
        return name.startswith(_CONTROLLER_PREFIXES)
    return False



class FillFormVariableParams(BaseModel):
    name: str = Field(description="Form field path, e.g. legal_name or address.country.")
    value: str = Field(description="Value visible on the document.")


class FillFormVariableResult(BaseModel):
    name: str
    filled: bool
    message: str = ""


def _blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, dict):
        return all(_blank(item) for item in value.values())
    if isinstance(value, list):
        return all(_blank(item) for item in value)
    return False


def _get_path(data: Any, path: str) -> Any:
    current = data
    for part in path.split("."):
        if current is None:
            return None
        if part.isdigit():
            idx = int(part)
            if not isinstance(current, list) or idx >= len(current):
                return None
            current = current[idx]
            continue
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _set_path(data: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    current: Any = data
    for i, part in enumerate(parts[:-1]):
        nxt = parts[i + 1]
        if part.isdigit():
            idx = int(part)
            while len(current) <= idx:
                current.append({})
            if not isinstance(current[idx], dict):
                current[idx] = {}
            current = current[idx]
            continue
        if nxt.isdigit():
            child = current.get(part)
            if not isinstance(child, list):
                child = []
                current[part] = child
            current = child
            continue
        child = current.get(part)
        if not isinstance(child, dict):
            child = {}
            current[part] = child
        current = child
    last = parts[-1]
    if last.isdigit():
        idx = int(last)
        while len(current) <= idx:
            current.append(None)
        current[idx] = value
        return
    current[last] = value


def _normalize_value(name: str, raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    leaf = name.split(".")[-1]
    if leaf in {"nationality", "country", "country_of_birth"}:
        code = text.upper()
        if len(code) == 2 and code.isalpha():
            return code
        return None
    if leaf == "phone":
        digits = _DIGITS_RE.sub("", text)
        if len(digits) < 7:
            return None
        return f"+{digits}"
    if leaf == "document_type":
        from api.compliance.document_extraction.schemas import canonical_id_type

        return canonical_id_type(text)
    if leaf == "document_number":
        half = len(text) // 2
        if half and text[:half] == text[half:]:
            return text[:half]
    return text


def allowed_form_names() -> list[str]:
    return [
        "legal_name",
        "constitution_date",
        "nationality",
        "rfc",
        "economic_activity",
        "phone",
        "email",
        "given_names",
        "surnames",
        "date_of_birth",
        "country_of_birth",
        "curp",
        "address.street",
        "address.exterior_number",
        "address.interior_number",
        "address.neighborhood",
        "address.municipality",
        "address.city",
        "address.state",
        "address.postal_code",
        "address.country",
        "identification.document_type",
        "identification.issuing_authority",
        "identification.document_number",
        "representative.given_names",
        "representative.surnames",
        "representative.date_of_birth",
        "representative.rfc",
        "representative.curp",
        "representative.identification.document_type",
        "representative.identification.issuing_authority",
        "representative.identification.document_number",
        "controllers.0.name",
        "controllers.0.rfc",
        "controllers.0.ownership_percentage",
        "controllers.0.email",
        "controllers.0.reason",
    ]


def form_field_snapshot(metadata: dict | None) -> tuple[dict[str, str], list[str]]:
    meta = metadata if isinstance(metadata, dict) else {}
    filled: dict[str, str] = {}
    empty: list[str] = []
    for name in allowed_form_names():
        current = _get_path(meta, name)
        if _blank(current):
            empty.append(name)
        else:
            filled[name] = str(current).strip()
    return filled, empty


def fill_form_variable_impl(
    entity, name: str, value: str, *, scope: str | None = None
) -> FillFormVariableResult:
    from api.compliance.pld_metadata import normalize_pld_entity_metadata

    key = (name or "").strip()
    if not _NAME_RE.match(key):
        return FillFormVariableResult(name=key, filled=False, message="unknown field")
    if not _field_in_scope(key, scope):
        return FillFormVariableResult(name=key, filled=False, message="out of scope")
    normalized = _normalize_value(key, value)
    if not normalized:
        return FillFormVariableResult(name=key, filled=False, message="empty value")
    entity.refresh_from_db()
    meta = dict(entity.metadata or {})
    current = _get_path(meta, key)
    if not _blank(current) and str(current).strip() == normalized:
        return FillFormVariableResult(name=key, filled=False, message="unchanged")
    _set_path(meta, key, normalized)
    try:
        entity.metadata = normalize_pld_entity_metadata(entity.person_type, meta)
        entity.save(update_fields=["metadata", "updated_at"])
    except (ValueError, TypeError) as exc:
        return FillFormVariableResult(name=key, filled=False, message=str(exc))
    return FillFormVariableResult(name=key, filled=True, message="ok")


def _text(value) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _name_key(value) -> str:
    text = unicodedata.normalize("NFD", str(value or "").casefold())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return " ".join(sorted(re.sub(r"[^\w]+", " ", text).split()))


def _apply_acta_controllers(entity, rows: list, scope: str | None) -> None:
    entity.refresh_from_db()
    current = (entity.metadata or {}).get("controllers") or []
    names = [
        _name_key(row.get("name")) if isinstance(row, dict) else "" for row in current
    ]
    typed = any(names)
    next_free = 0
    for row in rows:
        if not isinstance(row, dict) or not _text(row.get("name")):
            continue
        key = _name_key(row["name"])
        if key in names:
            index = names.index(key)
        elif typed:
            continue
        else:
            index = next_free
            next_free += 1
        for leaf in ("name", "rfc", "ownership_percentage", "reason"):
            raw = _text(row.get(leaf))
            name = f"controllers.{index}.{leaf}"
            if raw and _blank(_get_path(entity.metadata, name)):
                fill_form_variable_impl(entity, name, raw, scope=scope)


def _representative_id_pairs(payload: dict) -> list[tuple[str, str | None]]:
    from api.compliance.document_extraction.schemas import canonical_id_type

    document_type = canonical_id_type(payload.get("document_subtype"))
    number = _text(payload.get("document_number")) or _text(payload.get("cic"))
    return [
        ("representative.given_names", _text(payload.get("given_names"))),
        ("representative.surnames", _text(payload.get("surnames"))),
        ("representative.date_of_birth", _text(payload.get("date_of_birth"))),
        ("representative.identification.document_type", document_type),
        ("representative.identification.document_number", number),
        (
            "representative.identification.issuing_authority",
            "INE" if document_type == "ine" else None,
        ),
    ]


def _representative_curp_pairs(payload: dict) -> list[tuple[str, str | None]]:
    return [
        ("representative.given_names", _text(payload.get("given_names"))),
        ("representative.surnames", _text(payload.get("surnames"))),
        ("representative.date_of_birth", _text(payload.get("date_of_birth"))),
        ("representative.curp", _text(payload.get("curp"))),
    ]


def apply_extraction_to_form(entity, kind: str, payload: dict) -> None:
    if not isinstance(payload, dict):
        return
    scope = KIND_SCOPES.get(kind)
    if kind == "id_representante":
        pairs = _representative_id_pairs(payload)
    elif kind == "curp_representante":
        pairs = _representative_curp_pairs(payload)
    elif kind == "acta_constitutiva":
        pairs = [
            ("legal_name", payload.get("legal_name")),
            ("constitution_date", payload.get("constitution_date")),
            ("rfc", payload.get("rfc")),
            ("economic_activity", payload.get("corporate_purpose")),
        ]
        address = payload.get("registered_address")
        if isinstance(address, dict):
            pairs.append(("nationality", address.get("country")))
    else:
        return
    for name, raw in pairs:
        if isinstance(raw, str) and raw.strip():
            fill_form_variable_impl(entity, name, raw, scope=scope)
    if kind == "acta_constitutiva":
        _apply_acta_controllers(entity, payload.get("controllers") or [], None)


def form_fill_prompt(entity, *, scope: str | None = None) -> str:
    filled, empty = form_field_snapshot(getattr(entity, "metadata", None))
    if scope:
        filled = {key: value for key, value in filled.items() if _field_in_scope(key, scope)}
        empty = [key for key in empty if _field_in_scope(key, scope)]
    return (
        "Current identification form state for this document's section only.\n"
        f"Filled: {json.dumps(filled, ensure_ascii=False)}\n"
        f"Empty: {json.dumps(empty)}\n"
        "Call fill_form_variable only for those fields. "
        "If a filled field disagrees with the document, call fill_form_variable "
        "with the document value. Do not invent RFC, dates, or addresses. "
        "Do not write fields from another section."
    )


def make_fill_form_variable_tool(
    entity, *, once: bool = False, scope: str | None = None
) -> dict:
    written: set[str] = set()

    def fill_form_variable(name: str, value: str) -> FillFormVariableResult:
        key = (name or "").strip()
        if once and key in written:
            return FillFormVariableResult(
                name=key, filled=False, message="already written"
            )
        result = fill_form_variable_impl(entity, name, value, scope=scope)
        if once and result.filled:
            written.add(key)
        return result

    return {
        "name": "fill_form_variable",
        "description": (
            "Write one identification-form field from this document's section. "
            "Do not write fields that belong to another section."
        ),
        "parameters": FillFormVariableParams,
        "function": fill_form_variable,
    }
