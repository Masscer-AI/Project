"""Import a stored CFDI batch into one voucher row per UUID."""

from __future__ import annotations

import logging

from django.db import transaction

from api.compliance.cfdi.parse import iter_xml_payloads, parse_cfdi
from api.compliance.models import PLDCfdiBatch, PLDCfdiVoucher

logger = logging.getLogger(__name__)


def _entity_rfc(entity) -> str:
    from api.compliance.cfdi.parse import normalize_rfc

    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    return normalize_rfc(str(meta.get("rfc") or ""))


def organization_rfc(organization) -> str:
    from api.compliance.models import PLDEntity

    self_entity = (
        PLDEntity.objects.filter(organization=organization, relationship__isnull=True)
        .only("metadata")
        .first()
    )
    if self_entity is None:
        return ""
    return _entity_rfc(self_entity)


def _pair_matches(parsed, org_rfc: str, counterparty_rfc: str) -> bool:
    if not org_rfc or not counterparty_rfc or org_rfc == counterparty_rfc:
        return False
    return {parsed.issuer_rfc, parsed.receiver_rfc} == {org_rfc, counterparty_rfc}


def import_cfdi_batch(batch_id: str) -> None:
    try:
        batch = PLDCfdiBatch.objects.select_related("organization", "entity").get(
            pk=batch_id
        )
    except (PLDCfdiBatch.DoesNotExist, ValueError):
        logger.warning("CFDI batch %s was not found", batch_id)
        return

    batch.status = PLDCfdiBatch.Status.PROCESSING
    batch.accepted_count = 0
    batch.duplicate_count = 0
    batch.conflict_count = 0
    batch.rejected_count = 0
    batch.out_of_scope_count = 0
    batch.error = ""
    batch.save(
        update_fields=[
            "status",
            "accepted_count",
            "duplicate_count",
            "conflict_count",
            "rejected_count",
            "out_of_scope_count",
            "error",
            "updated_at",
        ]
    )

    if batch.entity.operations_skipped:
        batch.entity.operations_skipped = False
        batch.entity.save(update_fields=["operations_skipped", "updated_at"])

    try:
        raw = batch.file.open("rb").read()
        payloads = list(iter_xml_payloads(raw, batch.original_filename))
    except ValueError as exc:
        batch.status = PLDCfdiBatch.Status.FAILED
        batch.error = str(exc)[:500]
        batch.save(update_fields=["status", "error", "updated_at"])
        return
    except Exception:
        logger.exception("CFDI batch %s could not be read", batch_id)
        batch.status = PLDCfdiBatch.Status.FAILED
        batch.error = "file-unreadable"
        batch.save(update_fields=["status", "error", "updated_at"])
        return

    org_rfc = organization_rfc(batch.organization)
    counterparty_rfc = _entity_rfc(batch.entity)
    pending_rfc = not org_rfc or not counterparty_rfc

    for _name, data in payloads:
        try:
            parsed = parse_cfdi(data)
        except ValueError:
            batch.rejected_count += 1
            continue
        if pending_rfc or not _pair_matches(parsed, org_rfc, counterparty_rfc):
            batch.out_of_scope_count += 1
            continue
        _store_voucher(batch, parsed)

    if pending_rfc:
        batch.status = PLDCfdiBatch.Status.PARTIAL
        batch.error = "pending-rfc"
    elif batch.accepted_count == 0 and batch.duplicate_count == 0 and batch.rejected_count:
        batch.status = PLDCfdiBatch.Status.FAILED
        batch.error = batch.error or "nothing-imported"
    elif batch.rejected_count or batch.out_of_scope_count or batch.conflict_count:
        batch.status = PLDCfdiBatch.Status.PARTIAL
    else:
        batch.status = PLDCfdiBatch.Status.PUBLISHED
    batch.save(
        update_fields=[
            "status",
            "accepted_count",
            "duplicate_count",
            "conflict_count",
            "rejected_count",
            "out_of_scope_count",
            "error",
            "updated_at",
        ]
    )


def _plain(value) -> str | None:
    if value is None:
        return None
    return format(value, "f")


def _store_voucher(batch: PLDCfdiBatch, parsed) -> None:
    with transaction.atomic():
        existing = (
            PLDCfdiVoucher.objects.select_for_update()
            .filter(organization=batch.organization, uuid=parsed.uuid)
            .first()
        )
        if existing is not None:
            amounts_differ = (
                existing.total != parsed.total
                or existing.payment_amount != parsed.payment_amount
            )
            if amounts_differ and not existing.conflict:
                existing.conflict = True
                existing.save(update_fields=["conflict", "updated_at"])
            if amounts_differ:
                batch.conflict_count += 1
            else:
                batch.duplicate_count += 1
            return
        PLDCfdiVoucher.objects.create(
            organization=batch.organization,
            entity=batch.entity,
            batch=batch,
            uuid=parsed.uuid,
            voucher_type=parsed.voucher_type,
            issued_at=parsed.issued_at,
            currency=parsed.currency,
            subtotal=parsed.subtotal,
            total=parsed.total,
            payment_amount=parsed.payment_amount,
            issuer_rfc=parsed.issuer_rfc,
            issuer_name=parsed.issuer_name,
            receiver_rfc=parsed.receiver_rfc,
            receiver_name=parsed.receiver_name,
            concept_base=parsed.concept_base,
            transferred_tax=parsed.transferred_tax,
            forma_pago=parsed.forma_pago,
            metodo_pago=parsed.metodo_pago,
            exchange_rate=parsed.exchange_rate,
            payment_applications=[
                {
                    "related_uuid": item.related_uuid,
                    "amount": _plain(item.amount),
                    "equivalence": _plain(item.equivalence),
                    "exchange_rate": _plain(item.exchange_rate),
                    "payment_currency": item.payment_currency,
                    "document_currency": item.document_currency,
                    "fiscal_mxn": _plain(item.fiscal_mxn),
                }
                for item in parsed.payment_applications
            ],
        )
        batch.accepted_count += 1
