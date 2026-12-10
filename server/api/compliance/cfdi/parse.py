"""Read one CFDI 4.0 XML into fields the operations totals can sum."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation

from defusedxml import ElementTree
from django.utils import timezone
from django.utils.dateparse import parse_datetime

CFDI_NS = "http://www.sat.gob.mx/cfd/4"
TFD_NS = "http://www.sat.gob.mx/TimbreFiscalDigital"
PAGO_NS = "http://www.sat.gob.mx/Pagos20"
NS = {"cfdi": CFDI_NS, "tfd": TFD_NS, "pago20": PAGO_NS}

MAX_CFDI_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
MAX_ZIP_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
STORED_TYPES = {"I", "E", "P", "N", "T"}


@dataclass(frozen=True)
class ParsedCfdi:
    uuid: str
    voucher_type: str
    issued_at: datetime | None
    currency: str
    subtotal: Decimal
    total: Decimal
    payment_amount: Decimal
    issuer_rfc: str
    issuer_name: str
    receiver_rfc: str
    receiver_name: str


def normalize_rfc(value: str) -> str:
    return "".join(str(value or "").upper().split()).replace("-", "")


def valid_rfc(value: str) -> bool:
    if len(value) not in (12, 13):
        return False
    return all(char.isalnum() or char in "Ñ&" for char in value)


def _decimal(value: str | None) -> Decimal:
    text = (value or "").strip()
    if not text:
        return Decimal("0.00")
    try:
        return Decimal(text).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError("invalid-amount") from exc


def _issued_at(value: str | None) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    parsed = parse_datetime(text)
    if parsed is None:
        raise ValueError("invalid-date")
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def parse_cfdi(data: bytes) -> ParsedCfdi:
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise ValueError("invalid-xml") from exc
    if root.tag != f"{{{CFDI_NS}}}Comprobante":
        raise ValueError("not-cfdi")

    voucher_type = (root.get("TipoDeComprobante") or "").strip().upper()
    if voucher_type not in STORED_TYPES:
        raise ValueError("unsupported-voucher-type")

    emisor = root.find("cfdi:Emisor", NS)
    receptor = root.find("cfdi:Receptor", NS)
    stamp = root.find(".//tfd:TimbreFiscalDigital", NS)
    if emisor is None or receptor is None or stamp is None:
        raise ValueError("incomplete-cfdi")

    uuid = (stamp.get("UUID") or "").strip().strip("{}").upper()
    if not uuid:
        raise ValueError("missing-uuid")

    issuer_rfc = normalize_rfc(emisor.get("Rfc") or "")
    receiver_rfc = normalize_rfc(receptor.get("Rfc") or "")
    if not issuer_rfc or not receiver_rfc:
        raise ValueError("missing-rfc")

    payment_amount = Decimal("0.00")
    currency = (root.get("Moneda") or "").strip().upper()
    if voucher_type == "P":
        payments = root.findall(".//pago20:Pago", NS)
        currencies = set()
        for payment in payments:
            payment_amount += _decimal(payment.get("Monto"))
            code = (payment.get("MonedaP") or "").strip().upper()
            if code:
                currencies.add(code)
        if len(currencies) > 1:
            raise ValueError("mixed-payment-currency")
        if currencies:
            currency = currencies.pop()

    return ParsedCfdi(
        uuid=uuid,
        voucher_type=voucher_type,
        issued_at=_issued_at(root.get("Fecha")),
        currency=currency,
        subtotal=_decimal(root.get("SubTotal")),
        total=_decimal(root.get("Total")),
        payment_amount=payment_amount,
        issuer_rfc=issuer_rfc,
        issuer_name=(emisor.get("Nombre") or "").strip()[:300],
        receiver_rfc=receiver_rfc,
        receiver_name=(receptor.get("Nombre") or "").strip()[:300],
    )


def iter_xml_payloads(raw: bytes, filename: str):
    """Yield (name, xml bytes) from one XML file or a ZIP of them."""
    name = (filename or "").lower()
    if name.endswith(".xml"):
        yield filename or "cfdi.xml", raw
        return
    if not name.endswith(".zip"):
        raise ValueError("unsupported-file-type")
    buffer = io.BytesIO(raw)
    if not zipfile.is_zipfile(buffer):
        raise ValueError("invalid-zip")
    buffer.seek(0)
    with zipfile.ZipFile(buffer) as archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ValueError("too-many-files")
        if sum(info.file_size for info in infos) > MAX_ZIP_UNCOMPRESSED_BYTES:
            raise ValueError("zip-too-large")
        found = False
        for info in infos:
            entry = info.filename.replace("\\", "/")
            if entry.startswith("/") or ".." in entry.split("/"):
                continue
            if not entry.lower().endswith(".xml"):
                continue
            found = True
            yield entry, archive.read(info)
        if not found:
            raise ValueError("zip-without-xml")
