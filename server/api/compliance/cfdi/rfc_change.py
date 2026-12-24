"""Change a stored RFC and drop the invoices that no longer belong to the pair."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from api.compliance.models import PLDAct, PLDBankMovement, PLDCfdiVoucher


def _rfc_of(entity) -> str:
    from api.compliance.cfdi.parse import normalize_rfc

    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    return normalize_rfc(str(meta.get("rfc") or ""))


def stale_vouchers(organization, org_rfc: str, entity=None, entity_rfc: str = "") -> list:
    vouchers = PLDCfdiVoucher.objects.filter(organization=organization).select_related("entity")
    if entity is not None:
        vouchers = vouchers.filter(entity=entity)
    stale = []
    for voucher in vouchers.only("id", "issuer_rfc", "receiver_rfc", "entity__metadata"):
        counterparty = entity_rfc if entity is not None else _rfc_of(voucher.entity)
        if {voucher.issuer_rfc, voucher.receiver_rfc} != {org_rfc, counterparty}:
            stale.append(voucher.id)
    return stale


def change_summary(voucher_ids: list) -> dict:
    return {
        "vouchers": len(voucher_ids),
        "acts": PLDAct.objects.filter(voucher_id__in=voucher_ids).count(),
    }


def remove_vouchers(voucher_ids: list) -> dict:
    summary = change_summary(voucher_ids)
    if not voucher_ids:
        return summary
    with transaction.atomic():
        act_ids = list(PLDAct.objects.filter(voucher_id__in=voucher_ids).values_list("id", flat=True))
        PLDBankMovement.objects.filter(voucher_id__in=voucher_ids).update(
            voucher=None, act=None, match_status=PLDBankMovement.MatchStatus.UNMATCHED
        )
        PLDBankMovement.objects.filter(act_id__in=act_ids).update(
            act=None, match_status=PLDBankMovement.MatchStatus.UNMATCHED
        )
        PLDAct.objects.filter(id__in=act_ids).delete()
        PLDCfdiVoucher.objects.filter(id__in=voucher_ids).delete()
    return summary


def record_change(metadata: dict, previous: str, current: str, user, reason: str, summary: dict) -> dict:
    updated = dict(metadata)
    history = list(updated.get("rfc_changes") or [])
    history.append(
        {
            "previous_rfc": previous,
            "new_rfc": current,
            "at": timezone.now().isoformat(),
            "by": getattr(user, "email", "") or getattr(user, "username", ""),
            "reason": reason,
            "removed_vouchers": summary["vouchers"],
            "removed_acts": summary["acts"],
        }
    )
    updated["rfc"] = current
    updated["rfc_changes"] = history
    return updated
