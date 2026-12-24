"""Read the threshold screen for one counterparty. The counterparty never receives it."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from api.compliance.cfdi.import_batch import organization_rfc
from api.compliance.models import (
    PLDAct,
    PLDBankMovement,
    PLDCfdiVoucher,
    PLDThresholdReview,
    PLDTransactionalProfile,
)
from api.compliance.thresholds.engine import (
    ACTIVITIES,
    CATALOG_CUTOFF,
    CATALOG_STATUS,
    CATALOG_VERSION,
    accumulation_findings,
    beneficial_owner_check,
    catalog_table,
    evaluate_act,
    profile_deviation,
    uma_on,
)


def _text(value) -> str | None:
    if value is None:
        return None
    return format(value, "f")


def _suggested_activity(entity) -> str | None:
    from api.compliance.risk.activities import resolve_vulnerable_activity

    match = resolve_vulnerable_activity(entity)
    code = str((match or {}).get("fraction") or "").replace(" Bis", "-Bis")
    return code if code in ACTIVITIES else None


def threshold_payload(entity) -> dict:
    today = timezone.localdate()
    acts = list(
        PLDAct.objects.filter(entity=entity)
        .prefetch_related("evidence")
        .order_by("legal_date", "created_at")
    )
    rows = [
        {
            "id": act.id,
            "activity": act.activity,
            "legal_date": act.legal_date,
            "base_mxn": act.base_mxn,
        }
        for act in acts
    ]
    accumulated = accumulation_findings(rows)
    act_payloads = []
    month_totals = defaultdict(lambda: Decimal("0"))
    incomplete_months = set()
    for act in acts:
        findings = evaluate_act(
            act.activity,
            act.legal_date,
            act.base_mxn,
            act.vat_mxn,
            act.instrument,
        )
        extra = accumulated.get(str(act.id))
        if extra is not None:
            findings.append(extra)
        else:
            findings.append(
                {
                    "code": "accumulation",
                    "state": "skip",
                    "amount": None,
                    "limit": None,
                    "uma": None,
                    "umas": None,
                }
            )
        month_key = act.legal_date.strftime("%Y-%m")
        if act.base_mxn is None:
            incomplete_months.add(month_key)
        else:
            month_totals[month_key] += act.base_mxn
        act_payloads.append(
            {
                "id": str(act.id),
                "activity": act.activity,
                "legal_date": act.legal_date.isoformat(),
                "base_mxn": _text(act.base_mxn),
                "vat_mxn": _text(act.vat_mxn),
                "instrument": act.instrument,
                "note": act.note,
                "voucher_id": str(act.voucher_id) if act.voucher_id else None,
                "findings": findings,
                "evidence": [
                    {
                        "id": str(item.id),
                        "kind": item.kind,
                        "filename": item.original_filename,
                    }
                    for item in act.evidence.all()
                ],
            }
        )

    profile = PLDTransactionalProfile.objects.filter(entity=entity).first()
    declared = profile.declared_monthly_mxn if profile else None
    deviation = profile_deviation(declared, dict(month_totals))
    if incomplete_months and deviation["status"] != "not_declared":
        deviation["status"] = "incomplete"
        deviation["incomplete_months"] = sorted(incomplete_months)

    movements = []
    for movement in PLDBankMovement.objects.filter(entity=entity).order_by(
        "booked_on", "created_at"
    ):
        movements.append(
            {
                "id": str(movement.id),
                "booked_on": movement.booked_on.isoformat(),
                "direction": movement.direction,
                "amount": _text(movement.amount),
                "currency": movement.currency,
                "reference": movement.reference,
                "match_status": movement.match_status,
                "voucher_id": str(movement.voucher_id) if movement.voucher_id else None,
                "act_id": str(movement.act_id) if movement.act_id else None,
            }
        )

    reviews = [
        {
            "id": str(review.id),
            "act_id": str(review.act_id) if review.act_id else None,
            "finding_code": review.finding_code,
            "note": review.note,
            "catalog_version": review.catalog_version,
            "reviewer": review.reviewer.username if review.reviewer_id else "",
            "created_at": review.created_at.isoformat(),
        }
        for review in PLDThresholdReview.objects.filter(entity=entity).select_related(
            "reviewer"
        )[:50]
    ]
    org_rfc = organization_rfc(entity.organization)
    act_by_voucher = {str(act.voucher_id): str(act.id) for act in acts if act.voucher_id}
    vouchers = [
        {
            "id": str(voucher.id),
            "uuid": voucher.uuid,
            "voucher_type": voucher.voucher_type,
            "direction": "issued" if org_rfc and voucher.issuer_rfc == org_rfc else "received",
            "total": _text(voucher.total),
            "concept_base": _text(voucher.concept_base),
            "transferred_tax": _text(voucher.transferred_tax),
            "forma_pago": voucher.forma_pago,
            "metodo_pago": voucher.metodo_pago,
            "currency": voucher.currency,
            "issued_at": voucher.issued_at.isoformat() if voucher.issued_at else None,
            "act_id": act_by_voucher.get(str(voucher.id)),
        }
        for voucher in PLDCfdiVoucher.objects.filter(entity=entity, voucher_type="I").order_by(
            "-issued_at"
        )[:100]
    ]
    return {
        "catalog": {
            "version": CATALOG_VERSION,
            "status": CATALOG_STATUS,
            "cutoff": CATALOG_CUTOFF,
            "uma": _text(uma_on(today)),
        },
        "activities": catalog_table(today),
        "suggested_activity": _suggested_activity(entity),
        "profile": deviation,
        "beneficial_owner": beneficial_owner_check(entity.person_type, entity.metadata),
        "acts": act_payloads,
        "movements": movements,
        "reviews": reviews,
        "vouchers": vouchers,
    }
