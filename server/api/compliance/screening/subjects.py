from __future__ import annotations

import re
import unicodedata

from api.compliance.screening.agents import screening_targets

FORM = "identification_form"
ACTA = "acta_constitutiva"
SHARE_MATRIX = "matriz_accionaria"
ACTA_ROLES = {"socio", "administrador_unico"}


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFD", str(value or "").casefold())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^\w&]+", " ", text).strip()


def _tokens(value: str) -> set[str]:
    return set(_fold(value).split())


def _joined(*parts) -> str:
    return " ".join(str(part).strip() for part in parts if part and str(part).strip())


def _subject(role: str, name: str, rfc: str = "", source: str = "") -> dict:
    return {
        "role": role,
        "name": (name or "").strip(),
        "rfc": (rfc or "").strip().upper(),
        "source": source or (ACTA if role in ACTA_ROLES else FORM),
    }


def _document_subjects(entity) -> list[dict]:
    exp = entity.current_expedient()
    if not exp:
        return []
    rows = []
    for doc in exp.documents.all():
        payload = doc.extracted_payload if isinstance(doc.extracted_payload, dict) else {}
        if doc.document_kind == "acta_constitutiva":
            for person in payload.get("shareholders") or []:
                if isinstance(person, dict):
                    rows.append(_subject("socio", person.get("name") or "", person.get("rfc") or "", ACTA))
            for person in payload.get("administrators") or []:
                if isinstance(person, dict) and person.get("role") == "administrador_unico":
                    rows.append(
                        _subject("administrador_unico", person.get("name") or "", person.get("rfc") or "", ACTA)
                    )
        elif doc.document_kind == "matriz_accionaria":
            for person in payload.get("holders") or []:
                if isinstance(person, dict):
                    rows.append(
                        _subject("socio", person.get("name") or "", person.get("rfc") or "", SHARE_MATRIX)
                    )
    return rows


def screening_subjects(entity, payload: dict) -> list[dict]:
    rows: list[dict] = []
    for check in payload.get("checks") or []:
        if isinstance(check, dict) and check.get("role"):
            rows.append(_subject(check["role"], check.get("name") or "", check.get("rfc") or ""))
    for target in screening_targets(entity):
        rows.append(_subject(target["role"], target["name"], target["rfc"]))
    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    rows.append(
        _subject(
            "empresa" if meta.get("legal_name") else "titular",
            meta.get("legal_name") or meta.get("name") or "",
            meta.get("rfc") or "",
        )
    )
    representative = meta.get("representative") if isinstance(meta.get("representative"), dict) else {}
    rows.append(
        _subject(
            "representante",
            _joined(
                representative.get("given_names"),
                representative.get("surnames")
                or _joined(representative.get("paternal_surname"), representative.get("maternal_surname")),
            ),
            representative.get("rfc") or "",
        )
    )
    for controller in meta.get("controllers") or []:
        if isinstance(controller, dict):
            rows.append(
                _subject("beneficiario_controlador", controller.get("name") or "", controller.get("rfc") or "")
            )
    rows.extend(_document_subjects(entity))
    return [row for row in rows if row["name"] or row["rfc"]]


def _matches_name(row: dict, wanted: set[str]) -> bool:
    return bool(row["name"]) and wanted <= _tokens(row["name"])


def _merged(rows: list[dict]) -> dict:
    roles: list[str] = []
    sources: list[str] = []
    for row in rows:
        if row["role"] not in roles:
            roles.append(row["role"])
        if row["source"] not in sources:
            sources.append(row["source"])
    names = [row["name"] for row in rows if row["name"]]
    name = next((value for value in names if value != value.upper()), names[0] if names else "")
    rfc = next((row["rfc"] for row in rows if row["rfc"]), "")
    return {
        "key": " ".join(sorted(_tokens(name))) or rfc,
        "name": name,
        "rfc": rfc,
        "roles": roles,
        "sources": sources,
    }


def subject_for_terms(subjects: list[dict], terms: list[str]) -> dict | None:
    joined = " ".join(str(term) for term in terms)
    compact = re.sub(r"\s+", "", joined).upper()
    by_rfc = [row for row in subjects if row["rfc"] and row["rfc"] == compact]
    if by_rfc:
        names = {_fold(row["name"]) for row in by_rfc if row["name"]}
        same_person = [
            row for row in subjects if row in by_rfc or (row["name"] and _fold(row["name"]) in names)
        ]
        return _merged(same_person)
    wanted = _tokens(joined)
    if not wanted:
        return None
    exact = [row for row in subjects if row["name"] and _tokens(row["name"]) == wanted]
    matched = exact or [row for row in subjects if _matches_name(row, wanted)]
    if not matched:
        return None
    anchor = _tokens(matched[0]["name"])
    return _merged([row for row in subjects if row["name"] and _tokens(row["name"]) == anchor] or matched)
