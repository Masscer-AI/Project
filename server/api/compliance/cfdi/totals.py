"""Totals for one counterparty. Invoiced, adjustments, and payments stay apart."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from django.utils import timezone
from django.utils.dateparse import parse_date

from api.compliance.cfdi.import_batch import organization_rfc
from api.compliance.models import PLDCfdiBatch, PLDCfdiVoucher


def _money(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01')):.2f}"


def _entity_rfc(entity) -> str:
    from api.compliance.cfdi.parse import normalize_rfc

    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    return normalize_rfc(str(meta.get("rfc") or ""))


def _empty_bucket() -> dict[str, Decimal]:
    return {
        "issued_gross": Decimal("0.00"),
        "issued_adjustments": Decimal("0.00"),
        "received_gross": Decimal("0.00"),
        "received_adjustments": Decimal("0.00"),
        "collections": Decimal("0.00"),
        "payments": Decimal("0.00"),
    }


def _batch_payload(batch: PLDCfdiBatch | None) -> dict | None:
    if batch is None:
        return None
    return {
        "id": str(batch.id),
        "status": batch.status,
        "source": batch.source,
        "original_filename": batch.original_filename,
        "accepted_count": batch.accepted_count,
        "duplicate_count": batch.duplicate_count,
        "conflict_count": batch.conflict_count,
        "rejected_count": batch.rejected_count,
        "out_of_scope_count": batch.out_of_scope_count,
        "error": batch.error,
        "period_start": batch.period_start.isoformat() if batch.period_start else None,
        "period_end": batch.period_end.isoformat() if batch.period_end else None,
    }


def parse_query_date(value: str | None) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    parsed = parse_date(text)
    if parsed is None:
        raise ValueError("invalid-date")
    return parsed


def operations_payload(entity, date_from: date | None = None, date_to: date | None = None) -> dict:
    org_rfc = organization_rfc(entity.organization)
    counterparty_rfc = _entity_rfc(entity)
    batches = PLDCfdiBatch.objects.filter(entity=entity).order_by("-created_at")
    latest = batches.first()
    vouchers = PLDCfdiVoucher.objects.filter(organization=entity.organization, entity=entity)
    if date_from is not None:
        start = timezone.make_aware(datetime.combine(date_from, datetime.min.time()))
        vouchers = vouchers.filter(issued_at__gte=start)
    if date_to is not None:
        end = timezone.make_aware(datetime.combine(date_to, datetime.max.time()))
        vouchers = vouchers.filter(issued_at__lte=end)

    if not org_rfc or not counterparty_rfc:
        coverage = "pending_rfc" if latest is not None else "not_analyzed"
    elif latest is None and not vouchers.exists():
        coverage = "not_analyzed"
    elif latest and (
        latest.status in {PLDCfdiBatch.Status.PARTIAL, PLDCfdiBatch.Status.FAILED}
        or latest.rejected_count
        or latest.out_of_scope_count
        or latest.conflict_count
    ):
        coverage = "partial"
    elif latest and latest.status in {
        PLDCfdiBatch.Status.RECEIVED,
        PLDCfdiBatch.Status.PROCESSING,
    }:
        coverage = "partial"
    else:
        coverage = "ready"

    buckets: dict[str, dict[str, Decimal]] = {}
    for voucher in vouchers.iterator():
        currency = voucher.currency or "MXN"
        bucket = buckets.setdefault(currency, _empty_bucket())
        if voucher.voucher_type == "I" and voucher.issuer_rfc == org_rfc:
            bucket["issued_gross"] += voucher.total
        elif voucher.voucher_type == "I" and voucher.receiver_rfc == org_rfc:
            bucket["received_gross"] += voucher.total
        elif voucher.voucher_type == "E" and voucher.issuer_rfc == org_rfc:
            bucket["issued_adjustments"] += voucher.total
        elif voucher.voucher_type == "E" and voucher.receiver_rfc == org_rfc:
            bucket["received_adjustments"] += voucher.total
        elif voucher.voucher_type == "P" and voucher.issuer_rfc == org_rfc:
            bucket["collections"] += voucher.payment_amount
        elif voucher.voucher_type == "P" and voucher.receiver_rfc == org_rfc:
            bucket["payments"] += voucher.payment_amount

    totals = []
    for currency in sorted(buckets):
        bucket = buckets[currency]
        totals.append(
            {
                "currency": currency,
                "issued_gross": _money(bucket["issued_gross"]),
                "issued_adjustments": _money(bucket["issued_adjustments"]),
                "issued_net": _money(bucket["issued_gross"] - bucket["issued_adjustments"]),
                "received_gross": _money(bucket["received_gross"]),
                "received_adjustments": _money(bucket["received_adjustments"]),
                "received_net": _money(
                    bucket["received_gross"] - bucket["received_adjustments"]
                ),
                "collections": _money(bucket["collections"]),
                "payments": _money(bucket["payments"]),
            }
        )

    return {
        "operations_requested": bool(entity.operations_requested),
        "operations_skipped": bool(entity.operations_skipped),
        "organization_rfc": org_rfc,
        "counterparty_rfc": counterparty_rfc,
        "coverage": coverage,
        "batch": _batch_payload(latest),
        "totals": totals,
    }
