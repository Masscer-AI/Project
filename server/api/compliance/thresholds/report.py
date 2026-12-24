"""Working report for the compliance officer. This is not an SPPLD filing."""

from __future__ import annotations

from api.compliance.thresholds.engine import CATALOG_STATUS, CATALOG_VERSION

LINES = {
    ("identify", "yes"): "Sí identifica.",
    ("identify", "no"): "No identifica.",
    ("identify", "missing"): "Falta el valor del acto. No se toma como cero.",
    ("identify", "always"): "Siempre identifica. Esta actividad no tiene monto mínimo.",
    ("individual_notice", "yes"): "Sí genera aviso individual.",
    ("individual_notice", "no"): "No genera aviso individual.",
    ("individual_notice", "missing"): "Falta el valor del acto para el aviso individual.",
    ("individual_notice", "always"): "Siempre genera aviso, sin importar el monto.",
    ("individual_notice", "review"): "El aviso depende de una condición que debe revisar una persona.",
    ("art32", "yes"): "Sí aplica la restricción de efectivo.",
    ("art32", "no"): "No aplica la restricción de efectivo.",
    ("art32", "missing"): "Faltan el valor o los impuestos. No se calcula la restricción.",
    ("art32", "na"): "El artículo 32 no limita el efectivo para esta actividad.",
    ("cash", "na"): "No se revisa efectivo para esta actividad.",
    ("cash", "yes"): "Hay hallazgo de efectivo.",
    ("cash", "no"): "No hay hallazgo de efectivo.",
    ("cash", "review"): "Falta el instrumento de pago.",
    ("accumulation", "yes"): "La acumulación del ciclo cruza el aviso.",
    ("accumulation", "no"): "La acumulación del ciclo no cruza el aviso.",
    ("accumulation", "review"): "El ciclo mezcla vigencias de la UMA y queda en revisión.",
    ("accumulation", "skip"): "Este acto no entra a la acumulación.",
    ("accumulation", "missing"): "Falta un importe de la acumulación.",
}

PROFILE = {
    "not_declared": "El perfil transaccional mensual no está declarado.",
    "within": "Los actos del mes no superan el perfil declarado.",
    "deviation": "Hay un mes por encima del perfil declarado.",
    "incomplete": "Falta el valor de algún acto. El mes no se cierra.",
}

OWNER = {
    "own": "La persona física es su propio beneficiario controlador.",
    "identified": "Hay un beneficiario controlador con más del 25 %.",
    "missing": "No hay beneficiario controlador identificado.",
    "percentage_missing": "Falta el porcentaje de participación. No se toma como cero.",
    "none_above_25": "Ninguna participación declarada supera el 25 %.",
}

MATCH = {
    "unmatched": "Sin operación que respalde el abono.",
    "ambiguous": "Hay varias coincidencias. No se eligió ninguna.",
    "proposed": "Coincidencia propuesta, sin confirmar.",
    "confirmed": "Coincidencia confirmada.",
}


def render_report(entity_name: str, payload: dict) -> str:
    lines = [
        "Reporte de trabajo PLD",
        f"Catálogo {payload['catalog']['version']} ({CATALOG_STATUS}). Corte {payload['catalog']['cutoff']}.",
        "Este documento no es un aviso del SPPLD. Los resultados son provisionales hasta que Cumplimiento apruebe el catálogo.",
        f"Contraparte: {entity_name or 'Sin nombre'}",
        "",
        f"Beneficiario controlador: {OWNER.get(payload['beneficial_owner']['status'], payload['beneficial_owner']['status'])}",
        f"Perfil transaccional: {PROFILE.get(payload['profile']['status'], payload['profile']['status'])}",
        "",
        "Actos",
    ]
    if not payload["acts"]:
        lines.append("No hay actos. Eso no significa que no hubo operaciones.")
    for act in payload["acts"]:
        lines.append(
            f"- {act['activity']} del {act['legal_date']}. "
            f"Valor: {_or_omitted(act['base_mxn'])}. Impuestos: {_or_omitted(act['vat_mxn'])}. "
            f"Instrumento: {act['instrument']}."
        )
        present = {item["kind"] for item in act["evidence"]}
        for kind, label in (
            ("contract", "Contrato"),
            ("xml", "XML"),
            ("transfer", "Comprobante de transferencia"),
        ):
            if kind not in present:
                lines.append(f"  {label}: omitido.")
        for finding in act["findings"]:
            sentence = LINES.get((finding["code"], finding["state"]), finding["state"])
            amount = finding.get("amount")
            limit = finding.get("limit")
            extra = ""
            if amount or limit:
                extra = f" Importe {_or_omitted(amount)}. Umbral {_or_omitted(limit)}."
            lines.append(f"  {sentence}{extra}")
    lines.append("")
    lines.append("Movimientos bancarios")
    if not payload["movements"]:
        lines.append("No hay estado de cuenta. El periodo queda sin revisar.")
    for movement in payload["movements"]:
        if movement["direction"] != "credit":
            continue
        lines.append(
            f"- {movement['booked_on']} {movement['amount']} {movement['currency']} "
            f"{movement['reference']}. {MATCH.get(movement['match_status'], movement['match_status'])}"
        )
    lines.append("")
    lines.append("Revisiones")
    if not payload["reviews"]:
        lines.append("Nadie ha dejado una nota de revisión.")
    for review in payload["reviews"]:
        lines.append(
            f"- {review['created_at']} {review['reviewer']} "
            f"{review['finding_code']} catálogo {review['catalog_version']}. {review['note']}"
        )
    lines.append("")
    lines.append(f"Versión del catálogo usada en este reporte: {CATALOG_VERSION}.")
    return "\n".join(lines) + "\n"


def _or_omitted(value) -> str:
    if value is None or value == "":
        return "omitido"
    return str(value)
