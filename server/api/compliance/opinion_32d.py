"""Read a SAT 32-D opinion. The accepted window is the current month or the previous one."""

from __future__ import annotations

import re
from datetime import date

MONTHS = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

CHAIN = re.compile(
    r"\|\|\s*([A-ZÑ&\d]{12,13})\s*\|\s*([^|\s]+)\s*\|\s*(\d{2})-(\d{2})-(\d{4})\s*\|\s*([PNpn])\s*\|"
)
SPANISH_DATE = re.compile(
    r"(\d{1,2})\s+de\s+([A-Za-zÁÉÍÓÚáéíóú]+)\s+de\s+(\d{4})",
    re.IGNORECASE,
)


def month_is_current_or_previous(issued: date, today: date) -> bool:
    issued_index = issued.year * 12 + issued.month
    today_index = today.year * 12 + today.month
    return 0 <= today_index - issued_index <= 1


def _issued_date(text: str) -> date | None:
    chain = CHAIN.search(text)
    if chain:
        day, month, year = (int(part) for part in chain.groups()[2:5])
        try:
            return date(year, month, day)
        except ValueError:
            return None
    match = SPANISH_DATE.search(text)
    if match is None:
        return None
    month = MONTHS.get(match.group(2).casefold())
    if month is None:
        return None
    try:
        return date(int(match.group(3)), month, int(match.group(1)))
    except ValueError:
        return None


def _sentido(text: str) -> str:
    chain = CHAIN.search(text)
    if chain:
        return "positivo" if chain.group(6).upper() == "P" else "negativo"
    upper = text.upper()
    if "NEGATIVO" in upper:
        return "negativo"
    if "POSITIVO" in upper:
        return "positivo"
    return ""


def _omissions(text: str) -> list[str]:
    start = text.lower().find("siguientes obligaciones")
    if start < 0:
        return []
    body = text[start:]
    for marker in ("Información importante", "Informacion importante", "Si no estás", "Si no estas", "Artículos:", "Articulos:"):
        end = body.find(marker)
        if end > 0:
            body = body[:end]
            break
    lines = []
    for raw in body.splitlines():
        line = " ".join(raw.split())
        if not line or "siguientes obligaciones" in line.lower():
            continue
        lines.append(line)
    if not lines:
        return []
    return [" ".join(lines)]


def _name(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    for index, line in enumerate(lines):
        if line.upper() in {"POSITIVO", "NEGATIVO"} and index:
            return lines[index - 1]
        if line.upper().endswith(" NEGATIVO"):
            return line[: -len(" NEGATIVO")].strip()
        if line.upper().endswith(" POSITIVO"):
            return line[: -len(" POSITIVO")].strip()
    return ""


def parse_opinion_text(text: str, *, today: date) -> dict:
    cleaned = text.replace("\x00", " ")
    sentido = _sentido(cleaned)
    issued = _issued_date(cleaned)
    if not sentido or issued is None:
        raise ValueError("unreadable")
    chain = CHAIN.search(cleaned)
    accepted = month_is_current_or_previous(issued, today)
    omissions = _omissions(cleaned)
    payload = {
        "sentido": sentido,
        "issued_on": issued.isoformat(),
        "rfc": chain.group(1) if chain else "",
        "folio": chain.group(2) if chain else "",
        "legal_name": _name(cleaned),
        "omissions": omissions,
        "accepted_month": accepted,
        "as_of": today.isoformat(),
    }
    payload["summary"] = cover_summary(payload)
    return payload


def cover_summary(payload: dict) -> str:
    issued = payload.get("issued_on") or ""
    try:
        shown = date.fromisoformat(issued).strftime("%d/%m/%Y")
    except ValueError:
        shown = issued or "sin fecha"
    sentido = "Positivo" if payload.get("sentido") == "positivo" else "Negativo"
    if payload.get("accepted_month"):
        window = "Vigente: el mes de emisión es el mes en curso o el anterior."
    else:
        window = "No se acepta: solo vale el mes en curso o el mes anterior."
    parts = [f"{sentido}. Emitida el {shown}. {window}"]
    omissions = payload.get("omissions") or []
    if omissions:
        parts.append(f"No ha presentado: {omissions[0]}")
    elif payload.get("sentido") == "positivo":
        parts.append("Al momento de la emisión, el SAT la veía al corriente.")
    return " ".join(parts)


def read_opinion_32d(raw: bytes, *, today: date) -> dict:
    import fitz

    document = fitz.open(stream=raw, filetype="pdf")
    try:
        text = "\n".join(page.get_text() for page in document)
    finally:
        document.close()
    if not text.strip():
        raise ValueError("unreadable")
    return parse_opinion_text(text, today=today)


def cover_lines(payload: dict | None) -> list[str]:
    if not payload:
        return ["No cargada."]
    lines = [cover_summary(payload)]
    if payload.get("folio"):
        lines.append(f"Folio: {payload['folio']}.")
    if payload.get("rfc"):
        lines.append(f"RFC del documento: {payload['rfc']}.")
    return lines
