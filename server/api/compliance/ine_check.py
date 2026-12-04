"""Validate extracted INE credentials against SUMA lista nominal."""

from __future__ import annotations

import logging
import re
from typing import Any

from django.conf import settings
from django.utils import timezone

from api.compliance.document_extraction.schemas import canonical_id_type

logger = logging.getLogger(__name__)

INE_DOCUMENT_KINDS = frozenset({"official_id", "id_representante", "id_controlador"})
FINAL_CLAVES = frozenset({"0", "1", "2", "3", "4", "5", "6", "7", "8"})


def suma_configured() -> bool:
    return bool(settings.SUMA_CLIENT_ID and settings.SUMA_CLIENT_SECRET)


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def citizen_identifier_from_ocr(ocr: str) -> str:
    digits = _digits(ocr)
    if len(digits) == 13:
        return digits[4:]
    return ""


def ine_request_fields(payload: dict | None) -> dict[str, str] | None:
    data = payload if isinstance(payload, dict) else {}
    subtype = canonical_id_type(data.get("document_subtype"))
    if subtype and subtype != "ine":
        return None
    cic = _digits(data.get("cic"))
    if len(cic) == 10:
        cic = cic[:9]
    if len(cic) != 9:
        cic = ""
    ocr = _digits(data.get("ocr") or data.get("ocr_line") or data.get("document_number"))
    if len(ocr) != 13:
        ocr = ""
    clave = re.sub(r"\s+", "", str(data.get("citizen_identifier") or "")).upper()
    if not re.fullmatch(r"[A-Z0-9]{13,18}", clave or ""):
        clave = ""
    emision = _digits(data.get("issue_number"))
    if len(emision) > 2:
        emision = emision[-2:]
    citizen = citizen_identifier_from_ocr(ocr)
    fields: dict[str, str] = {}
    if cic:
        fields["cic"] = cic
        if citizen:
            fields["identificadorCiudadano"] = citizen
        return fields
    if clave and emision:
        fields["claveElector"] = clave
        fields["numeroEmision"] = emision.zfill(2)
        return fields
    if ocr:
        fields["ocr"] = ocr
        return fields
    return None


def _cache_key(fields: dict[str, str]) -> str:
    return "|".join(f"{key}={fields[key]}" for key in sorted(fields))


def _cached_result(expedient, fields: dict[str, str], document_id: str) -> dict | None:
    wanted = _cache_key(fields)
    for other in expedient.documents.exclude(pk=document_id):
        check = other.ine_check if isinstance(other.ine_check, dict) else {}
        if str(check.get("request_key") or "") != wanted:
            continue
        result = check.get("result")
        if isinstance(result, dict) and str(result.get("claveMensaje") or "") in FINAL_CLAVES:
            return result
    return None


def _result_from_api(payload: dict) -> dict:
    return {
        "estatus": str(payload.get("estatus") or ""),
        "claveMensaje": str(payload.get("claveMensaje") or ""),
        "mensaje": str(payload.get("mensaje") or ""),
        "codigoValidacion": str(payload.get("codigoValidacion") or ""),
        "claveElector": str(payload.get("claveElector") or ""),
        "numeroEmision": str(payload.get("numeroEmision") or ""),
        "anioRegistro": str(payload.get("anioRegistro") or ""),
        "anioEmision": str(payload.get("anioEmision") or ""),
        "vigencia": str(payload.get("vigencia") or ""),
        "ocr": str(payload.get("ocr") or ""),
    }


def _save(doc, payload: dict) -> None:
    doc.ine_check = payload
    doc.save(update_fields=["ine_check", "updated_at"])


def _skipped(doc, now: str) -> dict:
    payload = {
        "status": "skipped",
        "checked_at": now,
        "error": "",
        "request_key": "",
        "result": {},
    }
    _save(doc, payload)
    return payload


def validate_document(doc) -> dict:
    kind = doc.document_kind or ""
    if kind not in INE_DOCUMENT_KINDS:
        return doc.ine_check if isinstance(doc.ine_check, dict) else {}

    extracted = doc.extracted_payload if isinstance(doc.extracted_payload, dict) else {}
    now = timezone.now().isoformat()
    existing = doc.ine_check if isinstance(doc.ine_check, dict) else {}
    existing_result = existing.get("result") if isinstance(existing.get("result"), dict) else {}
    if str(existing_result.get("claveMensaje") or "") in FINAL_CLAVES:
        return existing

    if not suma_configured():
        return _skipped(doc, now)

    fields = ine_request_fields(extracted)
    if not fields:
        return _skipped(doc, now)

    _save(
        doc,
        {
            "status": "pending",
            "checked_at": now,
            "error": "",
            "request_key": _cache_key(fields),
            "result": {},
        },
    )

    from api.compliance.suma_client import SumaAPIError, SumaRetryableError, SumaClient

    cached = _cached_result(doc.expedient, fields, str(doc.id))
    if cached:
        payload = {
            "status": "succeeded",
            "checked_at": timezone.now().isoformat(),
            "error": "",
            "request_key": _cache_key(fields),
            "result": cached,
        }
        _save(doc, payload)
        return payload

    try:
        client = SumaClient()
        raw = client.validate_ine(request_id=str(doc.id), **fields)
        payload = {
            "status": "succeeded",
            "checked_at": timezone.now().isoformat(),
            "error": "",
            "request_key": _cache_key(fields),
            "result": _result_from_api(raw),
        }
        _save(doc, payload)
        return payload
    except SumaRetryableError:
        raise
    except SumaAPIError as exc:
        logger.warning("SUMA INE check failed for %s: %s", doc.id, exc)
        return mark_unavailable(doc, request_key=_cache_key(fields))
    except Exception:
        logger.exception("SUMA INE check failed for %s", doc.id)
        return mark_unavailable(doc, request_key=_cache_key(fields))


def mark_unavailable(doc, *, request_key: str | None = None) -> dict:
    existing = doc.ine_check if isinstance(doc.ine_check, dict) else {}
    key = request_key
    if key is None:
        key = str(existing.get("request_key") or "")
    payload = {
        "status": "failed",
        "checked_at": timezone.now().isoformat(),
        "error": "suma-unavailable",
        "request_key": key,
        "result": {},
    }
    _save(doc, payload)
    return payload
