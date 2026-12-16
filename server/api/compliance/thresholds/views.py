"""Org-only threshold screen. The counterparty does not receive these results."""

from __future__ import annotations

import csv
import io
import json
from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.http import HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from api.authenticate.decorators.token_required import token_required
from api.compliance.access import get_pld_organization_for_user
from api.compliance.models import (
    PLDAct,
    PLDActEvidence,
    PLDBankMovement,
    PLDCfdiVoucher,
    PLDEntity,
    PLDThresholdReview,
    PLDTransactionalProfile,
)
from api.compliance.thresholds.engine import CATALOG_VERSION
from api.compliance.thresholds.match import match_movements
from api.compliance.thresholds.payload import threshold_payload
from api.compliance.thresholds.report import render_report
from api.compliance.thresholds.statement_pdf import statement_rows_from_pdf


def _org_or_404(request):
    org = get_pld_organization_for_user(request.user)
    if org is None:
        return None, JsonResponse(
            {"error": "PLD is not enabled for this organization"},
            status=404,
        )
    return org, None


def _entity_or_404(org, entity_id):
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


def _body(request):
    try:
        payload = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return None, JsonResponse({"error": "invalid-json"}, status=400)
    if not isinstance(payload, dict):
        return None, JsonResponse({"error": "invalid-json"}, status=400)
    return payload, None


def _money(value):
    if value is None or value == "":
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("invalid-amount") from exc
    if amount < 0:
        raise ValueError("invalid-amount")
    return amount.quantize(Decimal("0.01"))


def _day(value: str) -> date:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError as exc:
        raise ValueError("invalid-date") from exc


def instrument_from_forma(code: str) -> str:
    if code == "01":
        return PLDAct.Instrument.CASH
    if code == "03":
        return PLDAct.Instrument.SPEI
    if not code:
        return PLDAct.Instrument.UNKNOWN
    return PLDAct.Instrument.OTHER


def _entity_name(entity) -> str:
    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    return str(meta.get("legal_name") or meta.get("name") or "").strip()


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDThresholdView(View):
    def get(self, request, entity_id):
        org, error = _org_or_404(request)
        if error:
            return error
        entity, error = _entity_or_404(org, entity_id)
        if error:
            return error
        return JsonResponse(threshold_payload(entity))


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDThresholdReportView(View):
    def get(self, request, entity_id):
        org, error = _org_or_404(request)
        if error:
            return error
        entity, error = _entity_or_404(org, entity_id)
        if error:
            return error
        body = render_report(_entity_name(entity), threshold_payload(entity))
        response = HttpResponse(body, content_type="text/plain; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="reporte-pld.txt"'
        return response


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDActListView(View):
    def post(self, request, entity_id):
        org, error = _org_or_404(request)
        if error:
            return error
        entity, error = _entity_or_404(org, entity_id)
        if error:
            return error
        payload, error = _body(request)
        if error:
            return error
        activity = str(payload.get("activity") or "").strip()
        if activity not in PLDAct.Activity.values:
            return JsonResponse({"error": "invalid-activity"}, status=400)
        voucher = None
        voucher_id = payload.get("voucher_id")
        if voucher_id:
            voucher = PLDCfdiVoucher.objects.filter(pk=voucher_id, entity=entity).first()
            if voucher is None:
                return JsonResponse({"error": "voucher-not-found"}, status=404)
        try:
            base = _money(payload.get("base_mxn"))
            vat = _money(payload.get("vat_mxn"))
            legal = payload.get("legal_date")
            legal_date = _day(legal) if legal else None
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        instrument = str(payload.get("instrument") or "").strip()
        if voucher is not None and voucher.currency == "MXN":
            if base is None:
                base = voucher.concept_base
            if vat is None:
                vat = voucher.transferred_tax
            if legal_date is None and voucher.issued_at is not None:
                legal_date = voucher.issued_at.date()
            if not instrument:
                instrument = instrument_from_forma(voucher.forma_pago)
        if legal_date is None:
            return JsonResponse({"error": "invalid-date"}, status=400)
        if instrument not in PLDAct.Instrument.values:
            instrument = PLDAct.Instrument.UNKNOWN
        PLDAct.objects.create(
            organization=org,
            entity=entity,
            voucher=voucher,
            activity=activity,
            legal_date=legal_date,
            base_mxn=base,
            vat_mxn=vat,
            instrument=instrument,
            note=str(payload.get("note") or "")[:300],
            created_by=request.user,
        )
        match_movements(entity)
        return JsonResponse(threshold_payload(entity), status=201)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDActEvidenceView(View):
    def post(self, request, entity_id, act_id):
        org, error = _org_or_404(request)
        if error:
            return error
        entity, error = _entity_or_404(org, entity_id)
        if error:
            return error
        act = PLDAct.objects.filter(pk=act_id, entity=entity).first()
        if act is None:
            return JsonResponse({"error": "act-not-found"}, status=404)
        kind = (request.POST.get("kind") or "").strip()
        if kind not in PLDActEvidence.Kind.values:
            return JsonResponse({"error": "invalid-kind"}, status=400)
        uploaded = request.FILES.get("file")
        if uploaded is None:
            return JsonResponse({"error": "file-required"}, status=400)
        raw = uploaded.read()
        if not raw:
            return JsonResponse({"error": "file-required"}, status=400)
        evidence = PLDActEvidence(
            act=act,
            kind=kind,
            original_filename=(uploaded.name or "")[:255],
            uploaded_by=request.user,
        )
        evidence.file.save(uploaded.name or "evidence.bin", ContentFile(raw), save=True)
        return JsonResponse(threshold_payload(entity), status=201)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDProfileView(View):
    def post(self, request, entity_id):
        org, error = _org_or_404(request)
        if error:
            return error
        entity, error = _entity_or_404(org, entity_id)
        if error:
            return error
        payload, error = _body(request)
        if error:
            return error
        try:
            declared = _money(payload.get("declared_monthly_mxn"))
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        PLDTransactionalProfile.objects.update_or_create(
            entity=entity,
            defaults={"declared_monthly_mxn": declared},
        )
        return JsonResponse(threshold_payload(entity))


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDBankMovementView(View):
    def post(self, request, entity_id):
        org, error = _org_or_404(request)
        if error:
            return error
        entity, error = _entity_or_404(org, entity_id)
        if error:
            return error
        uploaded = request.FILES.get("file")
        if uploaded is None:
            return JsonResponse({"error": "file-required"}, status=400)
        filename = (uploaded.name or "").lower()
        raw = uploaded.read()
        if filename.endswith(".pdf"):
            try:
                rows = statement_rows_from_pdf(raw)
            except ValueError as exc:
                return JsonResponse({"error": str(exc)}, status=400)
        else:
            try:
                text = raw.decode("utf-8-sig")
                rows = list(csv.DictReader(io.StringIO(text)))
            except UnicodeDecodeError:
                return JsonResponse({"error": "invalid-csv"}, status=400)
            if not rows:
                return JsonResponse({"error": "invalid-csv"}, status=400)
        created = []
        for row in rows:
            normalized = {
                (key or "").strip().lower(): (value or "").strip() for key, value in row.items()
            }
            try:
                booked = _day(normalized.get("fecha") or "")
                amount = _money(normalized.get("importe"))
            except ValueError as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            if amount is None:
                return JsonResponse({"error": "invalid-amount"}, status=400)
            kind = (normalized.get("tipo") or "").lower()
            if kind in {"abono", "credit"}:
                direction = PLDBankMovement.Direction.CREDIT
            elif kind in {"cargo", "debit"}:
                direction = PLDBankMovement.Direction.DEBIT
            else:
                return JsonResponse({"error": "invalid-direction"}, status=400)
            created.append(
                PLDBankMovement(
                    organization=org,
                    entity=entity,
                    booked_on=booked,
                    direction=direction,
                    amount=amount,
                    currency=(normalized.get("moneda") or "MXN").upper()[:8],
                    reference=(normalized.get("referencia") or "")[:120],
                )
            )
        PLDBankMovement.objects.bulk_create(created)
        match_movements(entity)
        return JsonResponse(threshold_payload(entity), status=201)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDBankMovementConfirmView(View):
    def post(self, request, entity_id, movement_id):
        org, error = _org_or_404(request)
        if error:
            return error
        entity, error = _entity_or_404(org, entity_id)
        if error:
            return error
        movement = PLDBankMovement.objects.filter(pk=movement_id, entity=entity).first()
        if movement is None:
            return JsonResponse({"error": "movement-not-found"}, status=404)
        if movement.match_status != PLDBankMovement.MatchStatus.PROPOSED:
            return JsonResponse({"error": "not-proposed"}, status=400)
        movement.match_status = PLDBankMovement.MatchStatus.CONFIRMED
        movement.save(update_fields=["match_status"])
        return JsonResponse(threshold_payload(entity))


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDThresholdReviewView(View):
    def post(self, request, entity_id):
        org, error = _org_or_404(request)
        if error:
            return error
        entity, error = _entity_or_404(org, entity_id)
        if error:
            return error
        payload, error = _body(request)
        if error:
            return error
        code = str(payload.get("finding_code") or "").strip()
        if not code:
            return JsonResponse({"error": "finding-required"}, status=400)
        act = None
        act_id = payload.get("act_id")
        if act_id:
            act = PLDAct.objects.filter(pk=act_id, entity=entity).first()
            if act is None:
                return JsonResponse({"error": "act-not-found"}, status=404)
        PLDThresholdReview.objects.create(
            organization=org,
            entity=entity,
            act=act,
            finding_code=code[:40],
            note=str(payload.get("note") or "")[:500],
            catalog_version=CATALOG_VERSION,
            reviewer=request.user,
        )
        return JsonResponse(threshold_payload(entity), status=201)
