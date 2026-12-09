"""List screening after identification is complete."""

from __future__ import annotations

import json
import logging
import re

from api.compliance.clarifications import answers_packet
from api.compliance.models import PLDExpedientDocument
from api.compliance.prequalification.pack import _compact_payload
from api.compliance.document_extraction.constants import (
    PLD_EXTRACTION_MODEL_SLUG,
    PLD_REASONING_EFFORT,
)
from api.compliance.screening.schemas import (
    ScreeningCheck,
    ScreeningResult,
    ScreeningSearch,
)
from api.compliance.screening.search_tool import (
    RFC_SEARCH_LISTS,
    search_watchlists_impl,
)
from api.org_lists.pld import is_org_list_slug, pld_list_catalog

logger = logging.getLogger(__name__)

INSTRUCTIONS = """
Eres el agente de cruce de listas PLD de Masscer.
Consulta solo mediante search_watchlists. No inventes coincidencias.
Reglas:
- Busca RFC de la persona moral, titular, representante y cada controlador.
- Busca nombres (varias llamadas si hay alias o orden distinto). AND por llamada.
- Distingue fuerza: exact (mismo RFC o nombre+fecha), strong, weak, none.
- SAT situacion desvirtuado o sentencia favorable no es escalate por si sola.
- ONU o SAT definitivo/presunto/firmes con coincidencia exacta => escalate.
- Una coincidencia en una lista subida de la organizacion (list_slug org_list:...)
  es escalate siempre.
- La identificacion ya esta precalificada. No pidas confirmar ni volver a subir
  INE, CURP u otro documento que ya este en `documents`.
- invitee_requests solo si un hit de lista es ambiguo y falta un dato que NO
  esta en `declared` ni en `documents`.
- summary para la contraparte: neutro (faltan datos o expediente en revision).
- human_notes interno para cumplimiento.
- Nunca afirmes que se consulto una lista si no llamaste la herramienta.
- Si documents[].curp_check trae un resultado RENAPO, usalo. claveMensaje 1 o
  status failed es indisponible, no una CURP falsa: sigue sin pedir aclaracion
  por eso. name_match mismatch abre aclaracion. No afirmes que se consulto
  RENAPO si curp_check esta vacio, skipped o failed.
- Si documents[].ine_check trae un resultado de lista nominal, usalo.
  claveMensaje 1 o status failed es indisponible: sigue sin pedir aclaracion
  por eso. Un desajuste de datos abre aclaracion. No afirmes que se consulto
  la lista nominal si ine_check esta vacio, skipped o failed.
""".strip()


def _clean_rfc(value) -> str:
    text = re.sub(r"\s+", "", str(value or "")).upper()
    if len(text) in {12, 13}:
        return text
    return ""


def screening_targets(entity) -> list[dict]:
    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    rows: list[dict] = []
    seen: set[str] = set()

    def add(role: str, name: str, value):
        rfc = _clean_rfc(value)
        if not rfc or rfc in seen:
            return
        seen.add(rfc)
        rows.append({"role": role, "name": (name or "").strip(), "rfc": rfc})

    company = str(meta.get("legal_name") or meta.get("name") or "").strip()
    add("empresa" if meta.get("legal_name") else "titular", company, meta.get("rfc"))
    representative = meta.get("representative") if isinstance(meta.get("representative"), dict) else {}
    rep_name = " ".join(
        part.strip()
        for part in (
            representative.get("given_names"),
            representative.get("surnames"),
        )
        if part and str(part).strip()
    )
    add("representante", rep_name, representative.get("rfc"))
    controllers = meta.get("controllers") if isinstance(meta.get("controllers"), list) else []
    single = meta.get("controller") if isinstance(meta.get("controller"), dict) else None
    if single and not controllers:
        controllers = [single]
    for item in controllers:
        if not isinstance(item, dict):
            continue
        add("beneficiario_controlador", str(item.get("name") or ""), item.get("rfc"))
    exp = entity.current_expedient()
    if exp:
        for doc in exp.documents.all():
            if getattr(doc, "document_kind", "") != "acta_constitutiva":
                continue
            payload = doc.extracted_payload if isinstance(doc.extracted_payload, dict) else {}
            for person in payload.get("shareholders") or []:
                if isinstance(person, dict):
                    add("socio", str(person.get("name") or ""), person.get("rfc"))
            for person in payload.get("administrators") or []:
                if isinstance(person, dict) and person.get("role") == "administrador_unico":
                    add("administrador_unico", str(person.get("name") or ""), person.get("rfc"))
    return rows


def _rfcs_from_entity(entity) -> list[str]:
    return [row["rfc"] for row in screening_targets(entity)]


def screening_name_queries(entity) -> list[str]:
    seen: set[str] = set()
    names: list[str] = []

    def add(value):
        text = " ".join(str(value or "").split())
        key = text.casefold()
        if not text or key in seen:
            return
        seen.add(key)
        names.append(text)

    for row in screening_targets(entity):
        add(row["name"])
    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    add(meta.get("legal_name"))
    add(meta.get("name"))
    representative = (
        meta.get("representative") if isinstance(meta.get("representative"), dict) else {}
    )
    add(
        " ".join(
            part.strip()
            for part in (
                representative.get("given_names"),
                representative.get("surnames"),
            )
            if part and str(part).strip()
        )
    )
    return names


def _organization_id(entity):
    org = getattr(entity, "organization", None)
    return getattr(org, "id", None) if org else None


def _record_search(log: list, result) -> None:
    from django.utils import timezone

    counts: dict[str, int] = {}
    names: dict[str, str] = {}
    for hit in result.hits:
        slug = str(getattr(hit, "list_slug", "") or "")
        counts[slug] = counts.get(slug, 0) + 1
        name = str(getattr(hit, "list_name", "") or "")
        if name:
            names[slug] = name
    listed = list(result.lists) or list(counts)
    log.append(
        {
            "terms": list(result.terms),
            "lists": listed,
            "hit_count": len(result.hits),
            "results": [
                {
                    "list_slug": slug,
                    "list_name": names.get(slug, ""),
                    "hit_count": counts.get(slug, 0),
                }
                for slug in listed
            ],
            "checked_at": timezone.now().isoformat(),
        }
    )


def _deterministic_rfc_hits(entity, log: list | None = None) -> list[dict]:
    hits = []
    organization_id = _organization_id(entity)
    for rfc in _rfcs_from_entity(entity):
        result = search_watchlists_impl(
            [rfc], list_slug=None, organization_id=organization_id
        )
        if log is not None:
            _record_search(log, result)
        for hit in result.hits:
            hits.append(hit.model_dump(mode="json"))
    return hits[:40]


def _deterministic_org_name_hits(entity, log: list | None = None) -> list[dict]:
    from api.compliance.screening.search_tool import (
        SearchWatchlistsResult,
        _org_list_hit,
    )
    from api.org_lists.pld import org_list_slug, search_organization_pld_records

    hits = []
    organization_id = _organization_id(entity)
    if organization_id is None:
        return hits
    for name in screening_name_queries(entity):
        rows = search_organization_pld_records(
            organization_id=organization_id,
            terms=[name],
            kind="name",
            limit=20,
        )
        converted = [_org_list_hit(row) for row in rows]
        if log is not None and converted:
            _record_search(
                log,
                SearchWatchlistsResult(
                    terms=[name],
                    lists=list(
                        dict.fromkeys(
                            org_list_slug(row.organization_list_id) for row in rows
                        )
                    ),
                    hits=converted,
                ),
            )
        hits.extend(hit.model_dump(mode="json") for hit in converted)
    return hits[:40]


def _merge_org_list_hits(output, *hit_groups: list[dict]) -> None:
    from api.compliance.screening.schemas import ScreeningHit

    uploaded: list[dict] = []
    for group in hit_groups:
        for row in group:
            if is_org_list_slug(row.get("list_slug")):
                uploaded.append(row)
    if not uploaded:
        return
    by_key = {
        (hit.list_slug, hit.reference_number): index
        for index, hit in enumerate(output.hits)
    }
    merged = list(output.hits)
    for row in uploaded:
        key = (str(row.get("list_slug") or ""), str(row.get("reference_number") or ""))
        payload = {
            "list_slug": key[0],
            "reference_number": key[1],
            "primary_name": str(row.get("primary_name") or ""),
            "strength": "exact",
            "situation": str(row.get("situation") or ""),
            "list_name": str(row.get("list_name") or ""),
        }
        if key in by_key:
            existing = merged[by_key[key]]
            merged[by_key[key]] = existing.model_copy(
                update={"strength": "exact", "list_name": payload["list_name"] or existing.list_name}
            )
        else:
            by_key[key] = len(merged)
            merged.append(ScreeningHit.model_validate(payload))
    output.hits = merged
    output.verdict = "escalate"


_ID_REASK = re.compile(
    r"ine|identificaci|clave de elector|credencial|constancia documental",
    re.I,
)


def _document_rows(entity) -> list[dict]:
    exp = entity.current_expedient()
    docs = []
    if not exp:
        return docs
    for doc in exp.documents.all():
        payload = doc.extracted_payload if isinstance(doc.extracted_payload, dict) else {}
        docs.append(
            {
                "slot_key": doc.slot_key,
                "document_kind": doc.document_kind,
                "original_filename": doc.original_filename,
                "extraction_status": doc.extraction_status,
                "extracted": _compact_payload(payload),
                "curp_check": (
                    doc.curp_check if isinstance(doc.curp_check, dict) else {}
                ),
                "ine_check": doc.ine_check if isinstance(doc.ine_check, dict) else {},
            }
        )
    return docs


def _has_extracted_official_id(entity) -> bool:
    for row in _document_rows(entity):
        if row["document_kind"] not in {
            "official_id",
            "id_representante",
            "id_controlador",
        }:
            continue
        if row["extraction_status"] != PLDExpedientDocument.ExtractionStatus.SUCCEEDED:
            continue
        extracted = row.get("extracted") or {}
        if extracted.get("document_number") or extracted.get("full_name"):
            return True
    return False


def _filter_screening_requests(entity, specs: list) -> list:
    if not _has_extracted_official_id(entity):
        return specs
    return [spec for spec in specs if not _ID_REASK.search(spec.prompt or "")]


def build_screening_packet(entity, rfc_hits: list | None = None) -> str:
    exp = entity.current_expedient()
    org_id = _organization_id(entity)
    pld_names = [row["name"] for row in pld_list_catalog(org_id)] if org_id else []
    packet = {
        "person_type": entity.person_type,
        "declared": entity.metadata if isinstance(entity.metadata, dict) else {},
        "documents": _document_rows(entity),
        "rfcs": _rfcs_from_entity(entity),
        "rfc_hits": rfc_hits if rfc_hits is not None else _deterministic_rfc_hits(entity),
        "prior_invitee_answers": [
            {
                **row,
                "document_extraction": (
                    _compact_payload(row["document_extraction"])
                    if isinstance(row.get("document_extraction"), dict)
                    else row.get("document_extraction")
                ),
            }
            for row in (answers_packet(exp) if exp else [])
        ],
        "lists_available": list(RFC_SEARCH_LISTS) + ["onu_csnu"] + pld_names,
    }
    return json.dumps(packet, ensure_ascii=False, default=str)


def run_screening(entity) -> ScreeningResult:
    from api.ai_layers.agent_loop import AgentLoop
    from api.compliance.screening.search_tool import make_search_watchlists_tool

    org = getattr(entity, "organization", None)
    billing_user_id = getattr(org, "owner_id", None) if org else None
    organization_id = getattr(org, "id", None) if org else None
    search_log: list[dict] = []
    rfc_hits = _deterministic_rfc_hits(entity, search_log)
    org_name_hits = _deterministic_org_name_hits(entity, search_log)
    loop = AgentLoop.create(
        provider="openai",
        tools=[make_search_watchlists_tool(search_log, organization_id=organization_id)],
        instructions=INSTRUCTIONS,
        model=PLD_EXTRACTION_MODEL_SLUG,
        output_schema=ScreeningResult,
        max_iterations=8,
        repair_model=PLD_EXTRACTION_MODEL_SLUG,
        reasoning_effort=PLD_REASONING_EFFORT,
    )
    from api.privacy.scope import using_privacy_organization

    with using_privacy_organization(organization_id):
        result = loop.run(
            [
                {
                    "role": "user",
                    "content": (
                        "Cruza este expediente con las listas. "
                        "Usa search_watchlists. Devuelve JSON del schema. Paquete:\n"
                        + build_screening_packet(entity, rfc_hits)
                    ),
                }
            ]
        )
    usage = result.usage or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    if billing_user_id and (prompt_tokens or completion_tokens):
        from api.consumption.actions import register_llm_interaction

        register_llm_interaction(
            billing_user_id,
            prompt_tokens,
            completion_tokens,
            PLD_EXTRACTION_MODEL_SLUG,
            organization_id=organization_id,
        )
    output = result.output
    if not isinstance(output, ScreeningResult):
        raise ValueError("Screening did not return structured output")
    by_ref = {
        str(row.get("reference_number") or ""): row
        for row in rfc_hits
    }
    enriched = []
    for hit in output.hits:
        row = by_ref.get(hit.reference_number) or {}
        situation = hit.situation or str(row.get("situation") or "")
        enriched.append(hit.model_copy(update={"situation": situation}))
    output.hits = enriched
    _merge_org_list_hits(output, rfc_hits, org_name_hits)
    output.searches = [ScreeningSearch.model_validate(row) for row in search_log]
    output.invitee_requests = _filter_screening_requests(
        entity, list(output.invitee_requests or [])
    )
    if output.invitee_requests and output.verdict == "clear":
        output.verdict = "needs_invitee_input"
    if not output.invitee_requests and output.verdict == "needs_invitee_input":
        if any(hit.strength in {"exact", "strong"} for hit in output.hits):
            output.verdict = "human_review"
        else:
            output.verdict = "clear"
    if any(is_org_list_slug(hit.list_slug) for hit in output.hits):
        output.verdict = "escalate"
    if not output.summary.strip():
        if output.invitee_requests:
            output.summary = "Necesitamos que confirmes algunos datos para continuar."
        elif output.verdict == "clear":
            output.summary = "Tu expediente sigue en revision interna."
        else:
            output.summary = "Tu expediente requiere revision adicional."
    by_rfc: dict[str, int] = {}
    for row in search_log:
        for term in row.get("terms") or []:
            by_rfc[str(term).upper()] = int(row.get("hit_count") or 0)
    output.checks = [
        ScreeningCheck(
            role=row["role"],
            name=row["name"],
            rfc=row["rfc"],
            hit_count=by_rfc.get(row["rfc"], 0),
        )
        for row in screening_targets(entity)
    ]
    return output
