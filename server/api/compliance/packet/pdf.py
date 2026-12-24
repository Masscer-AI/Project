from __future__ import annotations

from zoneinfo import ZoneInfo

from django.utils import timezone

import fitz

from api.compliance.invites import entity_display_name
from api.compliance.opinion_32d import cover_lines
from api.compliance.pld_document_slots import document_slots_for_entity

MEXICO_TZ = ZoneInfo("America/Mexico_City")
ROLE_LABELS = {
    "empresa": "empresa",
    "titular": "titular",
    "representante": "representante legal",
    "beneficiario_controlador": "beneficiario controlador",
    "socio": "socio",
    "administrador_unico": "administrador único",
}
A4 = (595, 842)
MARGIN = 52
BODY_SIZE = 10.5
TITLE_SIZE = 14


def _addr(meta: dict) -> str:
    raw = meta.get("address")
    if not isinstance(raw, dict):
        return ""
    parts = [
        raw.get("street"),
        raw.get("exterior_number"),
        raw.get("interior_number"),
        raw.get("neighborhood"),
        raw.get("municipality") or raw.get("city"),
        raw.get("state"),
        raw.get("postal_code"),
        raw.get("country"),
    ]
    return ", ".join(str(part).strip() for part in parts if part and str(part).strip())


def _controllers(meta: dict) -> list[str]:
    rows = []
    raw = meta.get("controllers")
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            extra = []
            if item.get("rfc"):
                extra.append(f"RFC {item['rfc']}")
            if item.get("ownership_percentage"):
                extra.append(f"{item['ownership_percentage']}%")
            if item.get("reason"):
                extra.append(str(item["reason"]).strip())
            rows.append(name + (f" ({', '.join(extra)})" if extra else ""))
    single = meta.get("controller")
    if not rows and isinstance(single, dict) and single.get("name"):
        rows.append(str(single["name"]).strip())
    if meta.get("is_own_controller") is True and not rows:
        rows.append("La misma persona fisica (beneficiario controlador).")
    return rows


def _opinion_lines(entity) -> list[str]:
    exp = entity.current_expedient()
    if not exp:
        return cover_lines(None)
    for doc in exp.documents.all():
        if doc.slot_key != "opinion_32d":
            continue
        payload = doc.extracted_payload if isinstance(doc.extracted_payload, dict) else None
        if doc.extraction_status != "succeeded" or not payload:
            return ["Cargada, pero todavía no se pudo leer."]
        return cover_lines(payload)
    return cover_lines(None)


def _document_lines(entity) -> list[str]:
    exp = entity.current_expedient()
    uploaded = {}
    if exp:
        uploaded = {doc.slot_key: doc for doc in exp.documents.all()}
    lines = []
    for slot in document_slots_for_entity(entity):
        doc = uploaded.get(slot["slot_key"])
        if not doc:
            continue
        if str(doc.slot_key).startswith("clarify:"):
            continue
        filename = doc.original_filename or slot["document_kind"]
        lines.append(f"- {filename} ({slot['document_kind']})")
    return lines


def _clarification_lines(exp) -> list[str]:
    from api.compliance.clarifications import answers_packet

    if not exp:
        return []
    lines = []
    for row in answers_packet(exp):
        lines.append(f"- {row.get('prompt') or ''}")
        if row.get("text_answer"):
            lines.append(f"  Respuesta: {row['text_answer']}")
        if row.get("document_filename"):
            lines.append(f"  Archivo: {row['document_filename']}")
        payload = row.get("document_extraction") or {}
        if not isinstance(payload, dict):
            continue
        if payload.get("summary"):
            lines.append(f"  Resumen: {payload['summary']}")
        for fact in payload.get("extractions") or []:
            if not isinstance(fact, dict):
                continue
            name = fact.get("extraction_name")
            value = fact.get("extraction_value")
            if name and value not in (None, ""):
                lines.append(f"  {name}: {value}")
    return lines


_MATRIX_LETTERS = {
    "weight_authenticity": "A Autenticidad del alta",
    "weight_identity": "B Identidad legal",
    "weight_controller": "C Beneficiario controlador",
    "weight_representative": "D Representante legal",
    "weight_activity": "E Actividad economica",
    "weight_geography": "F Riesgo geografico",
    "weight_transactional": "G Perfil transaccional",
    "weight_integrity": "H Integridad documental",
    "weight_screening": "I Cruce de listas",
    "weight_conduct": "J Conducta y senales",
}


def _expedient(entity):
    return entity.current_expedient()


def _mexico_time(value) -> str:
    return timezone.localtime(value, MEXICO_TZ).strftime(
        "%d/%m/%Y %H:%M (hora del centro de México)"
    )


def _subject_lines(entity, raw: dict) -> list[str]:
    from api.compliance.screening.subjects import screening_subjects, subject_for_terms

    subjects = screening_subjects(entity, raw)
    people: dict[str, dict] = {}
    for row in raw.get("searches") or []:
        if not isinstance(row, dict):
            continue
        subject = subject_for_terms(subjects, [str(term) for term in row.get("terms") or []])
        if subject and subject["key"] not in people:
            people[subject["key"]] = subject
    lines = []
    for subject in people.values():
        roles = ", ".join(ROLE_LABELS.get(role, role) for role in subject["roles"])
        rfc = f", RFC {subject['rfc']}" if subject["rfc"] else ", sin RFC"
        lines.append(f"- {subject['name']} ({roles}{rfc})")
    return lines


def _ppe_lines(entity) -> list[str]:
    if not getattr(entity, "ppe_screening_enabled", False):
        return [
            "No se consultó la lista de personas políticamente expuestas (PEP) "
            "para esta contraparte."
        ]
    exp = _expedient(entity)
    if not exp or getattr(exp, "ppe_status", "") != "succeeded":
        return ["La consulta PEP no ha terminado."]
    payload = exp.ppe_payload if isinstance(exp.ppe_payload, dict) else {}
    lines = []
    for row in payload.get("checks") or []:
        if isinstance(row, dict):
            role = ROLE_LABELS.get(row.get("role") or "", row.get("role") or "persona")
            lines.append(
                f"- {row.get('name') or 'sin nombre'} ({role}): "
                f"{int(row.get('hit_count') or 0)} coincidencias PEP"
            )
    return lines or ["La consulta PEP no tuvo personas que consultar."]


def _screening_lines(entity) -> list[str]:
    exp = _expedient(entity)
    if not exp:
        return ["Sin cruce de listas."]
    raw = exp.screening_payload if isinstance(exp.screening_payload, dict) else {}
    if getattr(exp, "screening_status", "") != "succeeded" or not raw:
        return ["Cruce de listas aun no terminado."]
    lines = []
    if raw.get("verdict"):
        lines.append(f"Resultado: {raw['verdict']}.")
    if raw.get("summary"):
        lines.append(str(raw["summary"]))
    checks = raw.get("checks") if isinstance(raw.get("checks"), list) else []
    for row in checks:
        if not isinstance(row, dict):
            continue
        who = row.get("name") or row.get("role") or "persona"
        lines.append(
            f"- {who} RFC {row.get('rfc') or 'sin RFC'}: "
            f"{int(row.get('hit_count') or 0)} coincidencias"
        )
    when = getattr(exp, "screened_at", None)
    if when:
        lines.append(f"Fecha de la consulta: {_mexico_time(when)}.")
    subjects = _subject_lines(entity, raw)
    if subjects:
        lines.append("Personas y empresas consultadas:")
        lines.extend(subjects)
    searches = raw.get("searches") if isinstance(raw.get("searches"), list) else []
    for row in searches:
        if not isinstance(row, dict):
            continue
        terms = " ".join(str(term) for term in (row.get("terms") or []) if term).strip()
        if not terms:
            terms = "sin término"
        results = row.get("results") if isinstance(row.get("results"), list) else []
        if results:
            for item in results:
                if not isinstance(item, dict):
                    continue
                label = str(item.get("list_name") or item.get("list_slug") or "lista")
                lines.append(
                    f"- «{terms}» en {label}: {int(item.get('hit_count') or 0)} coincidencias"
                )
            continue
        labels = ", ".join(str(slug) for slug in (row.get("lists") or []) if slug)
        lines.append(
            f"- «{terms}» en {labels or 'listas no registradas'}: "
            f"{int(row.get('hit_count') or 0)} coincidencias"
        )
    hits = raw.get("hits") if isinstance(raw.get("hits"), list) else []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        lines.append(
            f"- Coincidencia: {hit.get('primary_name') or 'sin nombre'} "
            f"en {hit.get('list_name') or hit.get('list_slug') or 'lista'} "
            f"({hit.get('strength') or ''})"
        )
    if not hits and not any(
        int(row.get("hit_count") or 0) for row in checks if isinstance(row, dict)
    ):
        lines.append("Ninguna persona aparece en las listas.")
    return lines


def _matrix_lines(entity) -> list[str]:
    exp = _expedient(entity)
    if not exp or getattr(exp, "screening_status", "") != "succeeded":
        return ["Matriz aun no calculada."]
    from api.compliance.risk.matrix_score import score_pld_matrix

    try:
        score = score_pld_matrix(entity, exp)
    except Exception:
        return ["Matriz no disponible."]
    profile = entity.matrix_profile
    lines = [
        f"Perfil de matriz: {profile.name if profile else 'Matriz base'}",
        f"Suma inherente: {score['inherent']}",
        f"Ajustes: {score['adjustments_total']}",
        f"Total: {score['total']} ({score['color']})",
    ]
    for row in score.get("lines") or []:
        label = _MATRIX_LETTERS.get(row.get("slug"), row.get("slug"))
        lines.append(
            f"- {label}: peso {row.get('weight')}, nota {row.get('rating')}, "
            f"aporte {row.get('points')}"
        )
    for row in score.get("adjustments") or []:
        lines.append(f"- Ajuste {row.get('slug')}: {row.get('points')}")
    return lines


def _paragraphs(entity) -> list[str]:
    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    org_name = entity.organization.name
    subject = entity_display_name(entity)
    today = timezone.localtime(timezone=MEXICO_TZ).strftime("%d/%m/%Y")
    person = (
        "persona moral"
        if entity.person_type == "persona_moral"
        else "persona fisica"
    )
    rfc = str(meta.get("rfc") or "").strip() or "no declarado"
    curp = str(meta.get("curp") or "").strip()
    activity = str(meta.get("economic_activity") or "").strip()
    address = _addr(meta)
    representative = meta.get("representative") if isinstance(meta, dict) else None
    rep_line = ""
    if isinstance(representative, dict):
        rep_name = " ".join(
            part.strip()
            for part in (
                representative.get("given_names"),
                representative.get("surnames")
                or " ".join(
                    p
                    for p in (
                        representative.get("paternal_surname"),
                        representative.get("maternal_surname"),
                    )
                    if p
                ),
            )
            if part and str(part).strip()
        )
        if rep_name:
            rep_line = f"Representante legal: {rep_name}."
            if representative.get("rfc"):
                rep_line += f" RFC {representative['rfc']}."

    blocks = [
        "EXPEDIENTE DE IDENTIFICACION (PLD / KYB)",
        f"Sujeto obligado: {org_name}",
        f"Contraparte: {subject} ({person})",
        f"Fecha: {today}",
        "",
        "Este documento resume los datos y documentos que la contraparte "
        "entrego para su expediente de identificacion. Al firmar, declara "
        "que la informacion es veridica y vigente, y que actuara de buena fe "
        "frente al sujeto obligado.",
        "",
        "OPINION DE CUMPLIMIENTO (32-D)",
        *_opinion_lines(entity),
        "",
        "DATOS DE IDENTIFICACION",
        f"RFC: {rfc}",
    ]
    if curp:
        blocks.append(f"CURP: {curp}")
    if activity:
        blocks.append(f"Actividad economica: {activity}")
    if address:
        blocks.append(f"Domicilio: {address}")
    if rep_line:
        blocks.append(rep_line)

    controllers = _controllers(meta)
    blocks.extend(["", "BENEFICIARIO(S) CONTROLADOR(ES)"])
    if controllers:
        blocks.extend(f"- {row}" for row in controllers)
    else:
        blocks.append("- No declarado en el formulario.")

    clarifications = _clarification_lines(entity.current_expedient())
    if clarifications:
        blocks.extend(
            [
                "",
                "ACLARACIONES",
                "Estas respuestas corrigen o completan los datos de arriba.",
            ]
        )
        blocks.extend(clarifications)

    docs = _document_lines(entity)
    blocks.extend(["", "DOCUMENTOS INTEGRADOS AL EXPEDIENTE"])
    if docs:
        blocks.extend(docs)
    else:
        blocks.append("- Sin archivos listados.")

    blocks.extend(["", "CRUCE DE LISTAS"])
    blocks.extend(_screening_lines(entity))
    blocks.extend(["", "CONSULTA PEP"])
    blocks.extend(_ppe_lines(entity))
    blocks.extend(["", "MATRIZ DE RIESGO PLD"])
    blocks.extend(_matrix_lines(entity))

    from api.compliance.packet.signatory import resolve_signatories

    firmantes = resolve_signatories(entity)
    blocks.extend(["", "FIRMANTES"])
    if firmantes:
        labels = {
            "representative": "representante legal",
            "controller": "beneficiario controlador",
            "counterparty": "contraparte",
            "company": "empresa",
        }
        for row in firmantes:
            role = labels.get(row["role"], row["role"])
            blocks.append(f"- {row['name']} ({role}) <{row['email']}>")
    else:
        blocks.append("- Pendiente de definir.")

    blocks.extend(
        [
            "",
            "DECLARACION",
            "Manifiesto que los datos y copias entregadas corresponden a la "
            "contraparte y, en su caso, a su representante y beneficiarios "
            "controladores. Me comprometo a informar cambios relevantes.",
        ]
    )
    return blocks


def render_text_pdf(paragraphs: list[str]) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=A4[0], height=A4[1])
    y = MARGIN
    for index, para in enumerate(paragraphs):
        size = TITLE_SIZE if index == 0 else BODY_SIZE
        if not para:
            y += 8
            continue
        written = False
        while not written:
            if y > A4[1] - MARGIN - 36:
                page = doc.new_page(width=A4[0], height=A4[1])
                y = MARGIN
            rect = fitz.Rect(MARGIN, y, A4[0] - MARGIN, A4[1] - MARGIN)
            unused = page.insert_textbox(rect, para, fontsize=size, fontname="helv")
            if unused < 0:
                if y <= MARGIN:
                    break
                page = doc.new_page(width=A4[0], height=A4[1])
                y = MARGIN
                continue
            y += rect.height - unused + 4
            written = True
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def build_identification_packet_pdf(entity) -> bytes:
    return render_text_pdf(_paragraphs(entity))


def build_clarification_report_pdf(entity, exp) -> bytes | None:
    lines = _clarification_lines(exp)
    if not lines:
        return None
    return render_text_pdf(
        [
            "REPORTE DE ACLARACIONES",
            "",
            f"Contraparte: {entity_display_name(entity)}",
            f"Emitido: {timezone.localtime(timezone=MEXICO_TZ).strftime('%d/%m/%Y')}",
            "",
            *lines,
        ]
    )


def build_review_report_pdf(entity, exp) -> bytes | None:
    from api.compliance.screening.review import review_report_lines

    lines = review_report_lines(exp)
    if not lines:
        return None
    return render_text_pdf(
        [
            "REVISIONES DEL CRUCE DE LISTAS",
            "",
            f"Contraparte: {entity_display_name(entity)}",
            f"Emitido: {timezone.localtime(timezone=MEXICO_TZ).strftime('%d/%m/%Y')}",
            "",
            *lines,
        ]
    )
