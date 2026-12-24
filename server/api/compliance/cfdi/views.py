"""Upload and read CFDI operations for one counterparty."""

from __future__ import annotations

import os
from datetime import date

from django.core.files.base import ContentFile
from django.db import transaction
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from api.authenticate.decorators.token_required import token_required
from api.compliance.access import get_pld_organization_for_user
from api.compliance.cfdi.import_batch import organization_rfc
from api.compliance.cfdi.parse import MAX_CFDI_UPLOAD_BYTES, normalize_rfc, valid_rfc
from api.compliance.cfdi.rfc_change import (
    change_summary,
    record_change,
    remove_vouchers,
    stale_vouchers,
)
from api.compliance.cfdi.totals import operations_payload, parse_query_date
from api.compliance.models import (
    PLD_CLOSED_STATUSES,
    PLDCfdiBatch,
    PLDEntity,
    PLDPersonType,
)


def _confirm_needed(summary: dict, reason_required: bool):
    return JsonResponse(
        {"error": "rfc-change-needs-confirm", "reason_required": reason_required, **summary},
        status=409,
    )


def _org_or_404(request):
    org = get_pld_organization_for_user(request.user)
    if org is None:
        return None, JsonResponse(
            {"error": "PLD is not enabled for this organization"},
            status=404,
        )
    return org, None


def _counterparty_or_404(org, entity_id):
    try:
        entity = PLDEntity.objects.get(pk=entity_id, organization=org)
    except (PLDEntity.DoesNotExist, ValueError):
        return None, JsonResponse({"error": "Entity not found"}, status=404)
    if entity.relationship is None:
        return None, JsonResponse(
            {"error": "The organization entity cannot be changed here"},
            status=400,
        )
    return entity, None


def _query_dates(request):
    try:
        return (
            parse_query_date(request.GET.get("from")),
            parse_query_date(request.GET.get("to")),
        ), None
    except ValueError:
        return None, JsonResponse({"error": "invalid-date"}, status=400)


def _period(value: str) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    parsed = parse_query_date(text)
    return parsed


def _store_upload(entity, user, source: str, uploaded, period_start, period_end):
    filename = uploaded.name or "cfdi.xml"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in {".xml", ".zip"}:
        return None, JsonResponse({"error": "unsupported-file-type"}, status=400)
    raw = uploaded.read()
    if not raw:
        return None, JsonResponse({"error": "file-required"}, status=400)
    if len(raw) > MAX_CFDI_UPLOAD_BYTES:
        return None, JsonResponse({"error": "file-too-large"}, status=400)
    batch = PLDCfdiBatch(
        organization=entity.organization,
        entity=entity,
        uploaded_by=user,
        source=source,
        status=PLDCfdiBatch.Status.RECEIVED,
        original_filename=filename[:255],
        period_start=period_start,
        period_end=period_end,
    )
    batch.file.save(filename, ContentFile(raw), save=False)
    batch.save()
    from api.compliance.tasks import process_pld_cfdi_batch

    process_pld_cfdi_batch.delay(str(batch.id))
    return batch, None


def assign_entity_rfc(entity, raw: str, user=None, confirmed: bool = False, reason: str = ""):
    """Set the counterparty RFC; a change drops the invoices of the old pair once confirmed."""
    normalized = normalize_rfc(raw or "")
    if not valid_rfc(normalized):
        return JsonResponse({"error": "invalid-rfc"}, status=400)
    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    current = normalize_rfc(str(meta.get("rfc") or ""))
    if current == normalized:
        return None
    if not current:
        updated = dict(meta)
        updated["rfc"] = normalized
        entity.metadata = updated
        return None
    expedient = entity.current_expedient()
    reason_required = bool(expedient and expedient.status in PLD_CLOSED_STATUSES)
    reason = (reason or "").strip()[:300]
    stale = stale_vouchers(entity.organization, organization_rfc(entity.organization), entity, normalized)
    summary = change_summary(stale)
    if (summary["vouchers"] or reason_required) and (not confirmed or (reason_required and not reason)):
        return _confirm_needed(summary, reason_required)
    with transaction.atomic():
        removed = remove_vouchers(stale)
        entity.metadata = record_change(meta, current, normalized, user, reason, removed)
        entity.save(update_fields=["metadata", "updated_at"])
    return None


def assign_organization_rfc(org, user, raw: str, confirmed: bool = False, reason: str = ""):
    """Set the company RFC; a change drops the invoices of every old pair once confirmed."""
    normalized = normalize_rfc(raw or "")
    if not valid_rfc(normalized):
        return JsonResponse({"error": "invalid-rfc"}, status=400)
    self_entity = PLDEntity.objects.filter(
        organization=org, relationship__isnull=True
    ).first()
    if self_entity is None:
        self_entity = PLDEntity(
            organization=org,
            person_type=PLDPersonType.PERSONA_MORAL,
            relationship=None,
            user=user,
            email="",
            metadata={"legal_name": org.name, "rfc": normalized},
        )
        self_entity.save()
        return None
    current = organization_rfc(org)
    if current == normalized:
        return None
    meta = dict(self_entity.metadata or {})
    if not current:
        meta["rfc"] = normalized
        self_entity.metadata = meta
        self_entity.save()
        return None
    stale = stale_vouchers(org, normalized)
    summary = change_summary(stale)
    if summary["vouchers"] and not confirmed:
        return _confirm_needed(summary, False)
    with transaction.atomic():
        removed = remove_vouchers(stale)
        self_entity.metadata = record_change(meta, current, normalized, user, (reason or "").strip()[:300], removed)
        self_entity.save()
    return None


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityCfdiOperationsView(View):
    def get(self, request, entity_id, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _counterparty_or_404(org, entity_id)
        if err:
            return err
        dates, err = _query_dates(request)
        if err:
            return err
        date_from, date_to = dates
        return JsonResponse(operations_payload(entity, date_from, date_to), status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityCfdiBatchView(View):
    def post(self, request, entity_id, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _counterparty_or_404(org, entity_id)
        if err:
            return err
        uploaded = request.FILES.get("file")
        if uploaded is None:
            return JsonResponse({"error": "file-required"}, status=400)
        try:
            period_start = _period(request.POST.get("from") or "")
            period_end = _period(request.POST.get("to") or "")
        except ValueError:
            return JsonResponse({"error": "invalid-date"}, status=400)
        batch, err = _store_upload(
            entity,
            request.user,
            PLDCfdiBatch.Source.ORG,
            uploaded,
            period_start,
            period_end,
        )
        if err:
            return err
        return JsonResponse(
            {
                "batch": {
                    "id": str(batch.id),
                    "status": batch.status,
                },
                "operations": operations_payload(entity),
            },
            status=202,
        )


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class MyPLDCfdiBatchView(View):
    def post(self, request, entity_id, *args, **kwargs):
        try:
            entity = PLDEntity.objects.select_related("organization").get(
                pk=entity_id,
                user=request.user,
            )
        except (PLDEntity.DoesNotExist, ValueError):
            return JsonResponse({"error": "Entity not found"}, status=404)
        if entity.relationship is None or not entity.operations_requested:
            return JsonResponse({"error": "operations-not-requested"}, status=403)
        uploaded = request.FILES.get("file")
        if uploaded is None:
            return JsonResponse({"error": "file-required"}, status=400)
        try:
            period_start = _period(request.POST.get("from") or "")
            period_end = _period(request.POST.get("to") or "")
        except ValueError:
            return JsonResponse({"error": "invalid-date"}, status=400)
        batch, err = _store_upload(
            entity,
            request.user,
            PLDCfdiBatch.Source.COUNTERPARTY,
            uploaded,
            period_start,
            period_end,
        )
        if err:
            return err
        return JsonResponse(
            {
                "batch": {
                    "id": str(batch.id),
                    "status": batch.status,
                },
                "operations": operations_payload(entity),
            },
            status=202,
        )
