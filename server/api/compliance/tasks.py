"""Celery tasks for PLD expedient document extraction."""

from __future__ import annotations

import logging

from celery import shared_task

from api.compliance.document_extraction.errors import public_extraction_error

logger = logging.getLogger(__name__)


def _save_extraction_fields(doc, fields: list[str], document_id: str) -> bool:
    from django.db import DatabaseError

    from api.compliance.models import PLDExpedientDocument

    if not PLDExpedientDocument.objects.filter(pk=document_id).exists():
        logger.warning(
            "PLD document %s was deleted during extraction; skipping save",
            document_id,
        )
        return False
    try:
        doc.save(update_fields=fields)
        return True
    except DatabaseError:
        if not PLDExpedientDocument.objects.filter(pk=document_id).exists():
            logger.warning(
                "PLD document %s was deleted during extraction; skipping save",
                document_id,
            )
            return False
        raise


def _extract_opinion_32d(doc, document_id: str) -> None:
    from django.utils import timezone

    from api.compliance.models import PLDExpedientDocument
    from api.compliance.opinion_32d import read_opinion_32d

    try:
        raw = doc.file.open("rb").read()
        payload = read_opinion_32d(raw, today=timezone.localdate())
        doc.extracted_payload = payload
        doc.extraction_status = PLDExpedientDocument.ExtractionStatus.SUCCEEDED
        doc.extracted_at = timezone.now()
        doc.extraction_error = ""
        _save_extraction_fields(
            doc,
            [
                "extracted_payload",
                "extraction_status",
                "extracted_at",
                "extraction_error",
                "updated_at",
            ],
            document_id,
        )
    except Exception as exc:
        if not PLDExpedientDocument.objects.filter(pk=document_id).exists():
            return
        logger.exception("32-D extraction failed for %s", document_id)
        doc.extraction_status = PLDExpedientDocument.ExtractionStatus.FAILED
        doc.extraction_error = public_extraction_error(exc)
        _save_extraction_fields(
            doc,
            ["extraction_status", "extraction_error", "updated_at"],
            document_id,
        )


@shared_task
def extract_pld_expedient_document(document_id: str, language: str = "en"):
    from django.utils import timezone

    from api.compliance.document_extraction import extract_document
    from api.compliance.models import PLDExpedientDocument

    try:
        doc = PLDExpedientDocument.objects.select_related(
            "expedient",
            "expedient__organization",
            "expedient__entity",
        ).get(pk=document_id)
    except (PLDExpedientDocument.DoesNotExist, ValueError):
        logger.warning("PLD document %s not found for extraction", document_id)
        return

    if doc.document_kind == "opinion_32d":
        _extract_opinion_32d(doc, document_id)
        return

    try:
        parsed = extract_document(doc, language=language)
        payload = parsed.model_dump(mode="json")
        from api.compliance.document_extraction.meta import extraction_meta

        payload["_meta"] = extraction_meta(doc, payload)
        doc.extracted_payload = payload
        doc.extraction_status = PLDExpedientDocument.ExtractionStatus.SUCCEEDED
        doc.extracted_at = timezone.now()
        doc.extraction_error = ""
        if not _save_extraction_fields(
            doc,
            [
                "extracted_payload",
                "extraction_status",
                "extracted_at",
                "extraction_error",
                "updated_at",
            ],
            document_id,
        ):
            return
        from api.compliance.curp_check import CURP_DOCUMENT_KINDS
        from api.compliance.ine_check import INE_DOCUMENT_KINDS

        if doc.document_kind in CURP_DOCUMENT_KINDS:
            validate_pld_curp.delay(document_id)
        if doc.document_kind in INE_DOCUMENT_KINDS:
            validate_pld_ine.delay(document_id)
    except Exception as exc:
        if not PLDExpedientDocument.objects.filter(pk=document_id).exists():
            logger.warning(
                "PLD document %s was deleted during extraction; skipping failure save",
                document_id,
            )
            return
        logger.exception("PLD extraction failed for %s", document_id)
        doc.extraction_status = PLDExpedientDocument.ExtractionStatus.FAILED
        doc.extraction_error = public_extraction_error(exc)
        _save_extraction_fields(
            doc,
            [
                "extraction_status",
                "extraction_error",
                "updated_at",
            ],
            document_id,
        )
        from api.compliance.clarifications import parse_clarification_slot, text_reviews

        if parse_clarification_slot(doc.slot_key or "") and any(
            state == "reviewing" for state in text_reviews(doc.expedient).values()
        ):
            settle_pld_clarifications.delay(str(doc.expedient_id))
        return

    from api.compliance.clarifications import (
        mark_answered,
        maybe_resume_stage,
        parse_clarification_slot,
    )
    from api.compliance.models import PLDClarificationRequest

    request_id = parse_clarification_slot(doc.slot_key)
    if request_id:
        req = PLDClarificationRequest.objects.filter(
            pk=request_id, expedient=doc.expedient
        ).first()
        payload = doc.extracted_payload if isinstance(doc.extracted_payload, dict) else {}
        if req and req.status == PLDClarificationRequest.Status.OPEN and payload.get("is_valid") is True:
            mark_answered(req)
        from api.compliance.clarifications import text_reviews

        reviewing = any(state == "reviewing" for state in text_reviews(doc.expedient).values())
        if (req and payload.get("is_valid") is True) or reviewing:
            settle_pld_clarifications.delay(str(doc.expedient_id))
        else:
            maybe_resume_stage(doc.expedient)
        return


SUMA_RETRY_COUNTDOWNS = (20, 60)


def _run_suma_check(task, document_id: str, *, label: str, validate, mark_failed):
    from api.compliance.models import PLDExpedientDocument
    from api.compliance.suma_client import SumaRetryableError

    try:
        doc = PLDExpedientDocument.objects.select_related("expedient").prefetch_related(
            "expedient__documents"
        ).get(pk=document_id)
    except (PLDExpedientDocument.DoesNotExist, ValueError):
        logger.warning("PLD document %s not found for %s check", document_id, label)
        return
    try:
        validate(doc)
    except SumaRetryableError as exc:
        retries = int(getattr(task.request, "retries", 0) or 0)
        if retries >= len(SUMA_RETRY_COUNTDOWNS):
            logger.warning(
                "SUMA %s check timed out for %s after %s attempts",
                label,
                document_id,
                retries + 1,
            )
            mark_failed(doc)
            return
        countdown = SUMA_RETRY_COUNTDOWNS[retries]
        logger.warning(
            "SUMA %s check timed out for %s; retrying in %ss (attempt %s/%s)",
            label,
            document_id,
            countdown,
            retries + 1,
            len(SUMA_RETRY_COUNTDOWNS) + 1,
        )
        raise task.retry(
            exc=exc,
            countdown=countdown,
            max_retries=len(SUMA_RETRY_COUNTDOWNS),
        )


@shared_task(bind=True)
def validate_pld_curp(self, document_id: str):
    from api.compliance.curp_check import mark_unavailable, validate_document

    _run_suma_check(
        self,
        document_id,
        label="CURP",
        validate=validate_document,
        mark_failed=mark_unavailable,
    )


@shared_task(bind=True)
def validate_pld_ine(self, document_id: str):
    from api.compliance.ine_check import mark_unavailable, validate_document

    _run_suma_check(
        self,
        document_id,
        label="INE",
        validate=validate_document,
        mark_failed=mark_unavailable,
    )


@shared_task
def settle_pld_clarifications(expedient_id: str):
    from api.compliance.clarifications import maybe_resume_stage
    from api.compliance.models import PLDExpedient, PLDExpedientDocument
    from api.compliance.prequalification.agents import settle_clarification_answers

    try:
        exp = PLDExpedient.objects.select_related("entity", "entity__organization").prefetch_related(
            "documents", "clarification_requests"
        ).get(pk=expedient_id)
    except (PLDExpedient.DoesNotExist, ValueError):
        logger.warning("PLD expedient %s not found for clarification settle", expedient_id)
        return
    pending = exp.documents.filter(
        slot_key__startswith="clarify:",
        extraction_status=PLDExpedientDocument.ExtractionStatus.PENDING,
    ).exists()
    if pending:
        return
    try:
        settle_clarification_answers(exp)
    except Exception:
        logger.exception("PLD clarification settle failed for %s", expedient_id)
        from api.compliance.clarifications import set_text_review, text_reviews

        for request_id, state in text_reviews(exp).items():
            if state == "reviewing":
                set_text_review(exp, request_id, "rejected")
    maybe_resume_stage(exp)


@shared_task
def prequalify_pld_expedient(expedient_id: str):
    from django.utils import timezone

    from api.compliance.models import PLDExpedient
    from api.compliance.prequalification import run_prequalification

    try:
        exp = PLDExpedient.objects.select_related(
            "entity", "entity__organization", "organization"
        ).prefetch_related("documents", "entity__expedients", "entity__expedients__documents").get(
            pk=expedient_id
        )
    except (PLDExpedient.DoesNotExist, ValueError):
        logger.warning("PLD expedient %s not found for prequalification", expedient_id)
        return

    entity = exp.entity
    exp.prequalification_status = PLDExpedient.PrequalificationStatus.PENDING
    exp.save(update_fields=["prequalification_status", "updated_at"])
    try:
        parsed = run_prequalification(entity)
        exp.prequalification_payload = parsed.model_dump(mode="json")
        exp.prequalification_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
        exp.prequalified_at = timezone.now()
        exp.save(
            update_fields=[
                "prequalification_payload",
                "prequalification_status",
                "prequalified_at",
                "updated_at",
            ]
        )
        from api.compliance.clarifications import replace_open_requests
        from api.compliance.models import PLDClarificationRequest

        replace_open_requests(
            exp,
            PLDClarificationRequest.Stage.IDENTIFICATION,
            list(parsed.invitee_requests or []),
        )
    except Exception:
        logger.exception("PLD prequalification failed for %s", expedient_id)
        exp.prequalification_status = PLDExpedient.PrequalificationStatus.FAILED
        exp.save(update_fields=["prequalification_status", "updated_at"])


@shared_task
def screen_pld_expedient(expedient_id: str):
    from django.utils import timezone

    from api.compliance.clarifications import replace_open_requests
    from api.compliance.models import PLDClarificationRequest, PLDExpedient
    from api.compliance.screening import run_screening

    try:
        exp = PLDExpedient.objects.select_related(
            "entity", "entity__organization", "organization"
        ).prefetch_related(
            "documents",
            "clarification_requests",
            "entity__expedients",
            "entity__expedients__documents",
        ).get(pk=expedient_id)
    except (PLDExpedient.DoesNotExist, ValueError):
        logger.warning("PLD expedient %s not found for screening", expedient_id)
        return

    entity = exp.entity
    exp.screening_status = PLDExpedient.PrequalificationStatus.PENDING
    exp.save(update_fields=["screening_status", "updated_at"])
    try:
        parsed = run_screening(entity)
        exp.screening_payload = parsed.model_dump(mode="json")
        exp.screening_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
        exp.screened_at = timezone.now()
        exp.save(
            update_fields=[
                "screening_payload",
                "screening_status",
                "screened_at",
                "updated_at",
            ]
        )
        replace_open_requests(
            exp,
            PLDClarificationRequest.Stage.SCREENING,
            list(parsed.invitee_requests or []),
        )
        if entity.ppe_screening_enabled:
            apply_ppe_screening(exp)
        from api.compliance.risk.evaluate import evaluate_risk_gate

        risk = evaluate_risk_gate(entity, exp)
        exp.risk_payload = risk.model_dump(mode="json")
        exp.risk_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
        exp.risked_at = timezone.now()
        exp.save(
            update_fields=[
                "risk_payload",
                "risk_status",
                "risked_at",
                "updated_at",
            ]
        )
    except Exception:
        logger.exception("PLD screening failed for %s", expedient_id)
        exp.screening_status = PLDExpedient.PrequalificationStatus.FAILED
        exp.save(update_fields=["screening_status", "updated_at"])


def apply_ppe_screening(exp) -> None:
    from django.utils import timezone

    from api.compliance.ppe import run_ppe_screening

    exp.ppe_status = exp.PrequalificationStatus.PENDING
    exp.save(update_fields=["ppe_status", "updated_at"])
    try:
        exp.ppe_payload = run_ppe_screening(exp.entity)
        exp.ppe_status = exp.PrequalificationStatus.SUCCEEDED
        exp.ppe_screened_at = timezone.now()
        exp.save(
            update_fields=["ppe_payload", "ppe_status", "ppe_screened_at", "updated_at"]
        )
    except Exception:
        logger.exception("PLD PPE screening failed for %s", exp.id)
        exp.ppe_status = exp.PrequalificationStatus.FAILED
        exp.save(update_fields=["ppe_status", "updated_at"])


@shared_task
def screen_ppe_pld_expedient(expedient_id: str):
    from api.compliance.models import PLDExpedient

    try:
        exp = PLDExpedient.objects.select_related("entity").get(pk=expedient_id)
    except (PLDExpedient.DoesNotExist, ValueError):
        logger.warning("PLD expedient %s not found for PPE screening", expedient_id)
        return
    if not exp.entity.ppe_screening_enabled:
        return
    apply_ppe_screening(exp)
    from api.compliance.packet import queue_signature_after_steps

    queue_signature_after_steps(exp.entity)


@shared_task
def dispatch_identification_packet(expedient_id: str):
    from api.compliance.models import PLDExpedient
    from api.compliance.packet import maybe_dispatch_identification_packet

    try:
        exp = PLDExpedient.objects.select_related(
            "entity", "entity__organization", "organization"
        ).get(pk=expedient_id)
    except (PLDExpedient.DoesNotExist, ValueError):
        logger.warning("PLD expedient %s not found for signature dispatch", expedient_id)
        return
    maybe_dispatch_identification_packet(exp)


@shared_task
def regenerate_pld_packet(expedient_id: str):
    from django.core.files.base import ContentFile
    from django.utils import timezone

    from api.compliance.models import PLDExpedient
    from api.compliance.packet.dispatch import _mark_packet_generation
    from api.compliance.packet.gamma import render_identification_packet_pdf

    try:
        exp = PLDExpedient.objects.select_related("entity").get(pk=expedient_id)
    except (PLDExpedient.DoesNotExist, ValueError):
        logger.warning("PLD expedient %s not found for packet regeneration", expedient_id)
        return
    try:
        pdf_bytes, generation = render_identification_packet_pdf(exp.entity)
    except Exception:
        logger.exception("Gamma packet regeneration failed for %s", expedient_id)
        _mark_packet_generation(exp, "failed")
        return
    filename = "expediente-identificacion.pdf"
    exp.packet_file.save(filename, ContentFile(pdf_bytes, name=filename), save=False)
    exp.packet_generated_at = timezone.now()
    exp.packet_generation_payload = generation
    exp.save(
        update_fields=[
            "packet_file",
            "packet_generated_at",
            "packet_generation_payload",
            "updated_at",
        ]
    )
    _mark_packet_generation(exp, "ready")


@shared_task
def process_pld_cfdi_batch(batch_id: str):
    from api.compliance.cfdi.import_batch import import_cfdi_batch

    import_cfdi_batch(batch_id)


@shared_task
def ingest_watchlists(force: bool = False):
    from api.compliance.watchlists.ingest import ingest_all_watchlists

    return ingest_all_watchlists(force=force)
