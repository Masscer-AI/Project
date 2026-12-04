"""Validate extracted CURPs against SUMA RENAPO."""

from __future__ import annotations

import logging
import re
from typing import Any

from django.conf import settings
from django.utils import timezone

from api.compliance.watchlists.normalize import fold_text, join_name_parts

logger = logging.getLogger(__name__)

CURP_DOCUMENT_KINDS = frozenset({"curp", "curp_representante", "curp_socios"})
FINAL_CLAVES = frozenset({"0", "3", "4"})
_CURP_RE = re.compile(r"^[A-Z0-9]{18}$")


def suma_configured() -> bool:
    return bool(settings.SUMA_CLIENT_ID and settings.SUMA_CLIENT_SECRET)


def normalize_curp(value: Any) -> str:
    text = re.sub(r"\s+", "", str(value or "")).upper()
    if _CURP_RE.match(text):
        return text
    return ""


def extracted_name(row: dict) -> str:
    full = str(row.get("full_name") or "").strip()
    if full:
        return full
    return join_name_parts(row.get("given_names"), row.get("surnames"))


def official_name(row: dict) -> str:
    return join_name_parts(
        row.get("nombre"),
        row.get("apellidoPaterno"),
        row.get("apellidoMaterno"),
    )


def compare_names(extracted: str, official: str) -> str:
    left = fold_text(extracted)
    right = fold_text(official)
    if not left or not right:
        return "unchecked"
    return "match" if left == right else "mismatch"


def curps_from_payload(payload: dict | None, document_kind: str) -> list[dict]:
    data = payload if isinstance(payload, dict) else {}
    rows: list[dict] = []
    seen: set[str] = set()

    def add(source: dict):
        curp = normalize_curp(source.get("curp"))
        if not curp or curp in seen:
            return
        seen.add(curp)
        rows.append({"curp": curp, "extracted_name": extracted_name(source)})

    if document_kind == "curp_socios":
        holders = data.get("holders")
        if isinstance(holders, list):
            for holder in holders:
                if isinstance(holder, dict):
                    add(holder)
        return rows
    add(data)
    return rows


def _cached_result(expedient, curp: str, document_id: str) -> dict | None:
    for other in expedient.documents.exclude(pk=document_id):
        check = other.curp_check if isinstance(other.curp_check, dict) else {}
        for row in check.get("results") or []:
            if not isinstance(row, dict):
                continue
            if row.get("curp") != curp:
                continue
            if str(row.get("claveMensaje") or "") in FINAL_CLAVES:
                return row
    return None


def _result_from_api(curp: str, extracted: str, payload: dict) -> dict:
    clave = str(payload.get("claveMensaje") or "")
    official = official_name(payload)
    return {
        "curp": curp,
        "estatus": str(payload.get("estatus") or ""),
        "claveMensaje": clave,
        "codigoValidacion": str(payload.get("codigoValidacion") or ""),
        "nombre": str(payload.get("nombre") or ""),
        "apellidoPaterno": str(payload.get("apellidoPaterno") or ""),
        "apellidoMaterno": str(payload.get("apellidoMaterno") or ""),
        "fechaNacimiento": str(payload.get("fechaNacimiento") or ""),
        "estatusCurp": str(payload.get("estatusCurp") or ""),
        "estatusCurpDesc": str(payload.get("estatusCurpDesc") or ""),
        "name_match": compare_names(extracted, official),
    }


def _reuse(cached: dict, extracted: str) -> dict:
    official = official_name(cached)
    row = dict(cached)
    row["name_match"] = compare_names(extracted, official)
    return row


def _save(doc, payload: dict) -> None:
    doc.curp_check = payload
    doc.save(update_fields=["curp_check", "updated_at"])


def validate_document(doc) -> dict:
    kind = doc.document_kind or ""
    if kind not in CURP_DOCUMENT_KINDS:
        return doc.curp_check if isinstance(doc.curp_check, dict) else {}

    extracted = doc.extracted_payload if isinstance(doc.extracted_payload, dict) else {}
    targets = curps_from_payload(extracted, kind)
    now = timezone.now().isoformat()

    if not suma_configured():
        payload = {
            "status": "skipped",
            "checked_at": now,
            "error": "",
            "results": [],
        }
        _save(doc, payload)
        return payload

    if not targets:
        payload = {
            "status": "skipped",
            "checked_at": now,
            "error": "",
            "results": [],
        }
        _save(doc, payload)
        return payload

    _save(
        doc,
        {
            "status": "pending",
            "checked_at": now,
            "error": "",
            "results": [],
        },
    )

    from api.compliance.suma_client import SumaAPIError, SumaRetryableError, SumaClient

    results: list[dict] = []
    try:
        client = SumaClient()
        for target in targets:
            curp = target["curp"]
            cached = _cached_result(doc.expedient, curp, str(doc.id))
            if cached:
                results.append(_reuse(cached, target["extracted_name"]))
                continue
            raw = client.validate_curp(request_id=str(doc.id), curp=curp)
            results.append(_result_from_api(curp, target["extracted_name"], raw))
    except SumaRetryableError:
        raise
    except SumaAPIError as exc:
        logger.warning("SUMA CURP check failed for %s: %s", doc.id, exc)
        return mark_unavailable(doc, results=results)
    except Exception:
        logger.exception("SUMA CURP check failed for %s", doc.id)
        return mark_unavailable(doc, results=results)

    payload = {
        "status": "succeeded",
        "checked_at": timezone.now().isoformat(),
        "error": "",
        "results": results,
    }
    _save(doc, payload)
    return payload


def mark_unavailable(doc, *, results: list | None = None) -> dict:
    existing = doc.curp_check if isinstance(doc.curp_check, dict) else {}
    rows = results
    if rows is None:
        raw = existing.get("results") or []
        rows = [row for row in raw if isinstance(row, dict)]
    payload = {
        "status": "failed",
        "checked_at": timezone.now().isoformat(),
        "error": "suma-unavailable",
        "results": rows,
    }
    _save(doc, payload)
    return payload
