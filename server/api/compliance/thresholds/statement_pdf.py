"""Read a text bank-statement PDF into the same rows a CSV already provides."""

from __future__ import annotations

import re
import unicodedata
from datetime import date

DATE_DMY = re.compile(r"\b(\d{2})[/-](\d{2})[/-](\d{4})\b")
DATE_YMD = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
AMOUNT = re.compile(r"(?<!\d)(\d{1,3}(?:,\d{3})+|\d+)\.(\d{2})(?!\d)")

CREDIT_WORDS = {"ABONO", "ABONOS", "DEPOSITO", "CREDITO"}
DEBIT_WORDS = {"CARGO", "CARGOS", "RETIRO", "COMISION", "DEBITO"}


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value.upper())
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


def _lines(raw: bytes) -> list[list[tuple[float, str]]]:
    import fitz

    document = fitz.open(stream=raw, filetype="pdf")
    grouped: list[list[tuple[float, str]]] = []
    try:
        for page in document:
            rows: dict[int, list[tuple[float, str]]] = {}
            for word in page.get_text("words"):
                x0, y0, _x1, _y1, text = word[:5]
                rows.setdefault(round(y0), []).append((x0, text))
            for key in sorted(rows):
                grouped.append(sorted(rows[key], key=lambda item: item[0]))
    finally:
        document.close()
    return grouped


def _headers(lines: list[list[tuple[float, str]]]):
    cargo = abono = saldo = None
    for line in lines:
        for x_pos, text in line:
            token = _fold(text)
            if token in {"CARGO", "CARGOS", "RETIRO"}:
                cargo = x_pos
            elif token in {"ABONO", "ABONOS", "DEPOSITO"}:
                abono = x_pos
            elif token.startswith("SALDO"):
                saldo = x_pos
        if cargo is not None or abono is not None:
            return cargo, abono, saldo
    return None, None, None


def _date(text: str) -> date | None:
    ymd = DATE_YMD.search(text)
    if ymd:
        year, month, day = (int(part) for part in ymd.groups())
    else:
        dmy = DATE_DMY.search(text)
        if dmy is None:
            return None
        day, month, year = (int(part) for part in dmy.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _amounts(line: list[tuple[float, str]]):
    found = []
    for x_pos, text in line:
        match = AMOUNT.search(text.replace(" ", ""))
        if match is None:
            continue
        whole = match.group(1).replace(",", "")
        found.append((x_pos, f"{whole}.{match.group(2)}"))
    return found


def _direction(line: list[tuple[float, str]], amount_x: float, headers) -> str | None:
    cargo, abono, saldo = headers
    tokens = {_fold(text) for _x, text in line}
    if tokens & CREDIT_WORDS and not tokens & DEBIT_WORDS:
        return "abono"
    if tokens & DEBIT_WORDS and not tokens & CREDIT_WORDS:
        return "cargo"
    anchors = [(name, pos) for name, pos in (("cargo", cargo), ("abono", abono)) if pos is not None]
    if not anchors:
        return None
    if saldo is not None and abs(amount_x - saldo) <= min(abs(amount_x - pos) for _name, pos in anchors):
        return None
    name, _pos = min(anchors, key=lambda item: abs(amount_x - item[1]))
    return "abono" if name == "abono" else "cargo"


def statement_rows_from_pdf(raw: bytes) -> list[dict]:
    lines = _lines(raw)
    if not any(line for line in lines):
        raise ValueError("pdf-sin-texto")
    headers = _headers(lines)
    rows = []
    for line in lines:
        text = " ".join(token for _x, token in line)
        booked = _date(text)
        amounts = _amounts(line)
        if booked is None or not amounts:
            continue
        chosen = None
        direction = None
        for amount_x, amount in amounts:
            candidate = _direction(line, amount_x, headers)
            if candidate is None:
                continue
            chosen = amount
            direction = candidate
            break
        if chosen is None or direction is None:
            continue
        reference = DATE_DMY.sub(" ", text)
        reference = DATE_YMD.sub(" ", reference)
        reference = AMOUNT.sub(" ", reference)
        rows.append(
            {
                "fecha": booked.isoformat(),
                "tipo": direction,
                "importe": chosen,
                "moneda": "USD" if "USD" in _fold(text) else "MXN",
                "referencia": " ".join(reference.split())[:120],
            }
        )
    if not rows:
        raise ValueError("pdf-sin-movimientos")
    return rows
