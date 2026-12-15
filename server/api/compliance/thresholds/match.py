"""Propose a bank match. A proposal is never a confirmation."""

from __future__ import annotations

from decimal import Decimal

from api.compliance.models import PLDAct, PLDBankMovement, PLDCfdiVoucher


def _same_money(left, right) -> bool:
    if left is None or right is None:
        return False
    return Decimal(left) == Decimal(right)


def match_movements(entity) -> None:
    vouchers = list(
        PLDCfdiVoucher.objects.filter(entity=entity).only(
            "id", "total", "payment_amount", "currency"
        )
    )
    acts = list(
        PLDAct.objects.filter(entity=entity).only(
            "id", "base_mxn", "vat_mxn"
        )
    )
    movements = PLDBankMovement.objects.filter(entity=entity).exclude(
        match_status=PLDBankMovement.MatchStatus.CONFIRMED
    )
    for movement in movements:
        if movement.direction != PLDBankMovement.Direction.CREDIT:
            movement.match_status = PLDBankMovement.MatchStatus.UNMATCHED
            movement.voucher = None
            movement.act = None
            movement.save(update_fields=["match_status", "voucher", "act"])
            continue
        voucher_hits = [
            row
            for row in vouchers
            if (row.currency or "MXN") == movement.currency
            and (
                _same_money(row.total, movement.amount)
                or _same_money(row.payment_amount, movement.amount)
            )
        ]
        act_hits = []
        for row in acts:
            if row.base_mxn is None or row.vat_mxn is None:
                continue
            if _same_money(row.base_mxn + row.vat_mxn, movement.amount):
                act_hits.append(row)
        movement.voucher = None
        movement.act = None
        if len(voucher_hits) == 1 and not act_hits:
            movement.voucher = voucher_hits[0]
            movement.match_status = PLDBankMovement.MatchStatus.PROPOSED
        elif len(act_hits) == 1 and not voucher_hits:
            movement.act = act_hits[0]
            movement.match_status = PLDBankMovement.MatchStatus.PROPOSED
        elif len(voucher_hits) + len(act_hits) > 1:
            movement.match_status = PLDBankMovement.MatchStatus.AMBIGUOUS
        else:
            movement.match_status = PLDBankMovement.MatchStatus.UNMATCHED
        movement.save(update_fields=["match_status", "voucher", "act"])
