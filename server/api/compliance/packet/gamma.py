from __future__ import annotations

import os

import requests
from django.utils import timezone

from api.ai_layers.tools.generate_gamma_presentation import (
    _api_key,
    _download_export,
    _headers,
    _poll_generation,
    _raise_for_gamma_status,
    GAMMA_API_BASE,
)
from api.compliance.invites import entity_display_name
from api.compliance.packet.pdf import _paragraphs, build_identification_packet_pdf

DEFAULT_TEMPLATE_ID = "g_w2dbces7knv7kwi"
PACKET_MAX_WAIT_SECONDS = 900


def expediente_template_id() -> str:
    raw = (os.environ.get("GAMMA_EXPEDIENTE_TEMPLATE_ID") or "").strip()
    return raw or DEFAULT_TEMPLATE_ID


def _prompt(entity) -> str:
    body = "\n".join(_paragraphs(entity))
    return (
        "Fill this one-page identification expediente with the facts below. "
        "When an aclaracion corrects an earlier fact, use the aclaracion. "
        "Use CRUCE DE LISTAS for the list-check status. Do not say those results are pending when that section has a result. "
        "Use MATRIZ DE RIESGO PLD for the A-J table: peso, nota, aporte, and the inherent sum. Do not say the score was missing from the prompt. "
        "Show the OPINION DE CUMPLIMIENTO (32-D) result on the first page, next to the counterparty data. "
        "For the people checked, list exactly the people in 'Personas y empresas consultadas', with their RFC as written there. "
        "Use CONSULTA PEP for any PEP statement. Do not say a PEP check was done when that section says it was not. "
        "Keep the template layout. Do not add or remove pages. Write in Spanish.\n\n"
        + body
    )


def render_identification_packet_pdf(entity) -> tuple[bytes, dict]:
    try:
        api_key = _api_key()
    except ValueError:
        return build_identification_packet_pdf(entity), {
            "engine": "local",
            "model": "PyMuPDF (sin modelo de IA)",
            "prompt": "\n".join(_paragraphs(entity)),
            "generated_at": timezone.now().isoformat(),
        }
    name = entity_display_name(entity)
    title = f"Expediente de identificacion — {name}"[:500]
    template_id = expediente_template_id()
    prompt = _prompt(entity)
    resp = requests.post(
        f"{GAMMA_API_BASE}/generations/from-template",
        headers=_headers(api_key),
        json={
            "gammaId": template_id,
            "prompt": prompt,
            "title": title,
            "exportAs": "pdf",
            "sharingOptions": {
                "workspaceAccess": "noAccess",
                "externalAccess": "noAccess",
            },
        },
        timeout=60,
    )

    _raise_for_gamma_status(resp, action="template generation create")
    generation_id = (resp.json() or {}).get("generationId")
    if not generation_id:
        raise ValueError("Gamma did not return a generationId.")
    status_data = _poll_generation(
        api_key, str(generation_id), max_wait_seconds=PACKET_MAX_WAIT_SECONDS
    )
    export_url = (status_data.get("exportUrl") or "").strip()
    if not export_url:
        raise ValueError("Gamma template generation completed without an exportUrl.")
    return _download_export(export_url), {
        "engine": "gamma",
        "model": "Gamma generations/from-template",
        "template_id": template_id,
        "generation_id": str(generation_id),
        "title": title,
        "prompt": prompt,
        "generated_at": timezone.now().isoformat(),
    }
