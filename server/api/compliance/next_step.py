from __future__ import annotations

from api.compliance.models import (
    PLDClarificationRequest,
    PLDExpedient,
    PLDExpedientStatus,
)

_RUNNING = PLDExpedient.PrequalificationStatus.PENDING
_FAILED = PLDExpedient.PrequalificationStatus.FAILED


def _step(code: str, actor: str, **params) -> dict:
    return {"code": code, "actor": actor, "params": params}


def _open_requests(exp: PLDExpedient, stage: str) -> int:
    return exp.clarification_requests.filter(
        stage=stage, status=PLDClarificationRequest.Status.OPEN
    ).count()


def _signature_step(exp: PLDExpedient) -> dict:
    request = exp.signature_request
    signers = (
        [
            {
                "name": signer.name,
                "email": signer.email,
                "status": signer.status,
                "signed_at": signer.signed_at.isoformat() if signer.signed_at else None,
            }
            for signer in request.signers.all()
        ]
        if request
        else []
    )
    return _step(
        "waiting_signature",
        "counterparty",
        signers=signers,
        sent_at=request.created_at.isoformat() if request else None,
    )


def _cross_reference_step(entity, exp: PLDExpedient) -> dict:
    from api.compliance.packet.dispatch import risk_declared
    from api.compliance.ppe import ppe_gate_passed
    from api.compliance.risk.activities import resolve_vulnerable_activity

    if exp.screening_status in ("", _RUNNING):
        return _step("screening_running", "system")
    if exp.screening_status == _FAILED:
        return _step("screening_failed", "system")
    open_screening = _open_requests(exp, PLDClarificationRequest.Stage.SCREENING)
    if open_screening:
        return _step("waiting_answer", "counterparty", count=open_screening)
    screening = exp.screening_payload if isinstance(exp.screening_payload, dict) else {}
    if screening.get("verdict") == "human_review":
        return _step("review_needed", "reviewer")
    if not ppe_gate_passed(entity, exp):
        return _step("ppe_running", "system")
    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    if not risk_declared(meta):
        return _step("waiting_declarations", "counterparty")
    if resolve_vulnerable_activity(entity) and not meta.get("notice_invoices_done"):
        return _step("waiting_notice_invoices", "counterparty")
    risk = exp.risk_payload if isinstance(exp.risk_payload, dict) else {}
    generation = risk.get("packet_generation")
    if generation == "writing":
        return _step("writing_packet", "system")
    if generation == "failed":
        return _step("packet_failed", "system")
    if risk.get("semaphore") != "green":
        return _step("risk_blocked", "reviewer", semaphore=risk.get("semaphore") or "")
    return _step("preparing_signature", "system")


def entity_next_step(entity, exp: PLDExpedient | None) -> dict:
    if not exp:
        return _step("not_started", "reviewer")
    if exp.signed_packet or exp.status in (
        PLDExpedientStatus.SIGNED,
        PLDExpedientStatus.DELIVERED,
    ):
        return _step(
            "signed",
            "done",
            completed_at=exp.completed_at.isoformat() if exp.completed_at else None,
        )
    if exp.signature_request_id or exp.status == PLDExpedientStatus.WAITING_SIGN:
        return _signature_step(exp)
    if exp.status == PLDExpedientStatus.ACTION_REQUIRED:
        return _step(
            "waiting_clarifications",
            "counterparty",
            count=_open_requests(exp, PLDClarificationRequest.Stage.IDENTIFICATION),
        )
    if exp.status == PLDExpedientStatus.CROSS_REFERENCE:
        return _cross_reference_step(entity, exp)
    if entity.relationship is None:
        return _step("own_file_filling", "reviewer")
    if not entity.invites.exists():
        return _step("invite_not_sent", "reviewer")
    return _step("counterparty_filling", "counterparty")
