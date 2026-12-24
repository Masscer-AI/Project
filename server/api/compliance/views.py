from __future__ import annotations

import json
import logging

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import FileResponse, JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from api.authenticate.decorators.token_required import token_required
from api.compliance.access import get_pld_organization_for_user
from api.compliance.bundle import (
    build_entity_bundle,
    build_organization_bundle,
    entity_folder,
)
from api.compliance.invites import (
    accept_pld_invite,
    create_or_rotate_pending_invite,
    entity_display_name,
    latest_invite_payload,
    public_invite_payload,
    register_user_from_pld_invite,
    send_pld_invite_email,
)
from api.compliance.models import (
    PLD_CLOSED_STATUSES,
    PLDEntity,
    PLDExpedient,
    PLDExpedientDocument,
    PLDExpedientStatus,
    PLDInvite,
    PLDMatrixProfile,
    PLDPersonType,
    PLDRelationship,
    WatchlistListSlug,
)
from api.compliance.pld_matrix import (
    base_points,
    clean_points,
    matrix_rows,
    profile_payload,
)
from api.compliance.runs import score_run_matrix, start_new_run
from api.compliance.screening.review import MAX_REVIEW_MESSAGE
from api.compliance.screening.search_tool import search_watchlists_impl

logger = logging.getLogger(__name__)


def _watchlist_catalog():
    from api.compliance.watchlists.catalog import catalog_rows

    return catalog_rows()


def _watchlist_search(request, org=None):
    from api.org_lists.pld import is_org_list_slug

    query = " ".join((request.GET.get("q") or "").split())
    if len(query) < 3 or len(query) > 200:
        return None, JsonResponse({"error": "invalid-query"}, status=400)
    list_slug = (request.GET.get("list") or "").strip()
    if (
        list_slug
        and list_slug not in WatchlistListSlug.values
        and not is_org_list_slug(list_slug)
    ):
        return None, JsonResponse({"error": "unknown-list"}, status=400)
    found = search_watchlists_impl(
        query.split(),
        list_slug=list_slug or None,
        limit=50,
        organization_id=getattr(org, "id", None),
    )
    hits = []
    for hit in found.hits:
        row = {
            "list_slug": hit.list_slug,
            "list_name": hit.list_name,
            "primary_name": hit.primary_name,
            "reference_number": hit.reference_number,
            "situation": hit.situation,
            "listed_on": hit.listed_on,
        }
        if org is not None and is_org_list_slug(hit.list_slug):
            row["organization_id"] = str(org.id)
        hits.append(row)
    return {"truncated": found.truncated, "results": hits}, None


def _watchlist_upload(request):
    from api.compliance.watchlists.catalog import SOURCE_BY_SLUG
    from api.compliance.watchlists.ingest import ingest_uploaded_file

    reasons = {
        "Official list file has no records": "no-records",
        "SAT CSV is missing an RFC header row": "sat-header",
    }
    uploaded = request.FILES.get("file")
    if uploaded is None:
        return JsonResponse({"error": "file-required"}, status=400)
    source = SOURCE_BY_SLUG.get((request.POST.get("list") or "").strip())
    if source is None or not source.parser:
        return JsonResponse({"error": "unknown-list"}, status=400)
    try:
        result = ingest_uploaded_file(source, uploaded.read())
    except Exception as exc:
        return JsonResponse({"error": reasons.get(str(exc), str(exc)[:500])}, status=400)
    return JsonResponse(
        {
            "status": result["status"],
            "list_slug": result["list_slug"],
            "record_count": result["record_count"],
        },
        status=200,
    )


def _packet_field(exp: PLDExpedient | None):
    if not exp:
        return None
    return exp.signed_packet or exp.packet_file or None


def _packet_response(exp: PLDExpedient | None):
    field = _packet_field(exp)
    if not field:
        return JsonResponse({"error": "packet-not-ready"}, status=404)
    filename = (
        "expediente-identificacion-firmado.pdf"
        if exp.signed_packet
        else "expediente-identificacion.pdf"
    )
    response = FileResponse(field.open("rb"), as_attachment=True, filename=filename)
    response["Content-Type"] = "application/pdf"
    return response


def _zip_response(handle, filename: str):
    response = FileResponse(handle, as_attachment=True, filename=filename)
    response["Content-Type"] = "application/zip"
    return response


def _frontend_base_url(request):
    from django.conf import settings

    frontend_url = getattr(settings, "FRONTEND_URL", "").rstrip("/")
    if not frontend_url:
        scheme = "https" if request.is_secure() else "http"
        frontend_url = f"{scheme}://{request.get_host()}"
    return frontend_url


def _entity_rfc(entity: PLDEntity) -> str:
    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    return str(meta.get("rfc") or "").strip()


def _risk_reasons(risk: dict) -> list[str]:
    raw = risk.get("reasons")
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if item][:5]


def _payload_hit_count(payload, *keys: str) -> int:
    if not isinstance(payload, dict):
        return 0
    total = 0
    for key in keys:
        rows = payload.get(key)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                total += int(row.get("hit_count") or 0)
            except (TypeError, ValueError):
                continue
    return total


_STATUS_RANK = {
    PLDExpedientStatus.DATA_COLLECTION: 0,
    PLDExpedientStatus.ACTION_REQUIRED: 1,
    PLDExpedientStatus.DOCUMENT_COLLECTION: 1,
    PLDExpedientStatus.CROSS_REFERENCE: 2,
    PLDExpedientStatus.WAITING_SIGN: 3,
    PLDExpedientStatus.SIGNED: 4,
    PLDExpedientStatus.DELIVERED: 4,
}


def _phase(rank: int, at: int) -> str:
    if rank > at:
        return "done"
    if rank == at:
        return "current"
    return "pending"


def _progress_steps(entity: PLDEntity, exp: PLDExpedient | None) -> list[dict]:
    status = exp.status if exp else ""
    rank = _STATUS_RANK.get(status, 0)
    lists = _phase(rank, 2)
    if exp and exp.screening_status == PLDExpedient.PrequalificationStatus.SUCCEEDED:
        lists = "done"
    elif exp and exp.screening_status == PLDExpedient.PrequalificationStatus.FAILED:
        lists = "current"
    if not entity.ppe_screening_enabled:
        pep = "skipped"
    elif exp and exp.ppe_status in (
        PLDExpedient.PrequalificationStatus.SUCCEEDED,
        PLDExpedient.PrequalificationStatus.FAILED,
    ):
        pep = "done"
    elif exp and exp.ppe_status == PLDExpedient.PrequalificationStatus.PENDING:
        pep = "current"
    else:
        pep = _phase(rank, 2)
    if exp and exp.risk_status == PLDExpedient.PrequalificationStatus.SUCCEEDED:
        risk = "done"
    elif exp and exp.risk_status == PLDExpedient.PrequalificationStatus.FAILED:
        risk = "current"
    else:
        risk = _phase(rank, 2)
    if status in (PLDExpedientStatus.SIGNED, PLDExpedientStatus.DELIVERED) or (
        exp and exp.signed_packet
    ):
        signature = "done"
    elif status == PLDExpedientStatus.WAITING_SIGN:
        signature = "current"
    else:
        signature = _phase(rank, 3)
    return [
        {"id": "data", "state": _phase(rank, 0)},
        {"id": "documents", "state": _phase(rank, 1)},
        {"id": "lists", "state": lists},
        {"id": "pep", "state": pep},
        {"id": "risk", "state": risk},
        {"id": "signature", "state": signature},
    ]


def _signature_state(exp: PLDExpedient | None) -> dict:
    if not exp:
        return {"status": "", "signer_count": 0}
    request = exp.signature_request
    signer_count = request.signers.count() if request else 0
    if exp.signed_packet or exp.status in (
        PLDExpedientStatus.SIGNED,
        PLDExpedientStatus.DELIVERED,
    ):
        return {"status": "signed", "signer_count": signer_count}
    if request or exp.status == PLDExpedientStatus.WAITING_SIGN or exp.packet_file:
        return {"status": "waiting", "signer_count": signer_count}
    return {"status": "", "signer_count": 0}


def _document_counts(entity: PLDEntity, exp: PLDExpedient | None) -> dict:
    from api.compliance.pld_document_slots import document_slots_for_entity

    required = [
        slot["slot_key"]
        for slot in document_slots_for_entity(entity)
        if slot.get("required")
    ]
    uploaded = set()
    if exp:
        uploaded = {doc.slot_key for doc in exp.documents.all()}
    return {
        "filled": sum(1 for key in required if key in uploaded),
        "required": len(required),
    }


def _matrix_brief(entity: PLDEntity, exp: PLDExpedient | None) -> dict | None:
    if not exp:
        return None
    if exp.entity_snapshot:
        scored = exp.entity_snapshot.get("matrix")
    else:
        scored = score_run_matrix(entity, exp)
    if not isinstance(scored, dict):
        return None
    return {"total": scored.get("total"), "color": scored.get("color") or ""}


def _entity_files(exp: PLDExpedient | None) -> dict:
    if not exp:
        return {"documents": [], "packet": ""}
    if exp.signed_packet:
        packet = "signed"
    elif exp.packet_file:
        packet = "draft"
    else:
        packet = ""
    return {
        "documents": [
            {
                "id": str(doc.id),
                "slot_key": doc.slot_key,
                "document_kind": doc.document_kind,
                "original_filename": doc.original_filename,
                "file_size": doc.file_size,
            }
            for doc in exp.documents.all()
            if doc.file
        ],
        "packet": packet,
    }


def _entity_progress(entity: PLDEntity) -> dict:
    from api.compliance.next_step import entity_next_step
    from api.compliance.screening.review import screening_requests
    from api.compliance.screening.subjects import screening_subjects

    exp = entity.current_expedient()
    risk = exp.risk_payload if exp and isinstance(exp.risk_payload, dict) else {}
    screening = (
        exp.screening_payload if exp and isinstance(exp.screening_payload, dict) else {}
    )
    return {
        "rfc": _entity_rfc(entity),
        "steps": _progress_steps(entity, exp),
        "next_step": entity_next_step(entity, exp),
        "documents": _document_counts(entity, exp),
        "screening_hit_count": _payload_hit_count(
            exp.screening_payload if exp else {}, "checks", "searches"
        ),
        "ppe_hit_count": _payload_hit_count(exp.ppe_payload if exp else {}, "checks"),
        "ppe_status": exp.ppe_status if exp else "",
        "matrix": _matrix_brief(entity, exp),
        "reasons": _risk_reasons(risk),
        "signature": _signature_state(exp),
        "recommended_action": risk.get("recommended_action") or "",
        "semaphore": risk.get("semaphore") or "",
        "screening_verdict": str(screening.get("verdict") or ""),
        "screening_notes": str(screening.get("human_notes") or ""),
        "screened_at": exp.screened_at.isoformat() if exp and exp.screened_at else None,
        "screening_reviews": list(exp.screening_reviews or []) if exp else [],
        "screening_requests": screening_requests(exp),
        "screening_searches": _screening_searches(
            screening, screening_subjects(entity, screening) if screening else None
        ),
        "files": _entity_files(exp),
    }


def _entity_display_name(entity: PLDEntity) -> str:
    meta = entity.metadata if isinstance(entity.metadata, dict) else {}
    for key in ("legal_name", "name"):
        value = str(meta.get(key) or "").strip()
        if value:
            return value
    if entity.relationship is None:
        return entity.organization.name
    return entity.email or ""


def _entity_payload(entity: PLDEntity) -> dict:
    expedient = entity.current_expedient()
    risk = (
        expedient.risk_payload
        if expedient and isinstance(expedient.risk_payload, dict)
        else {}
    )
    return {
        "id": str(entity.id),
        "person_type": entity.person_type,
        "relationship": entity.relationship,
        "display_name": _entity_display_name(entity),
        "email": entity.email or "",
        "rfc": _entity_rfc(entity),
        "ppe_screening_enabled": bool(entity.ppe_screening_enabled),
        "operations_requested": bool(entity.operations_requested),
        "operations_skipped": bool(entity.operations_skipped),
        "matrix_profile": (
            {"id": str(entity.matrix_profile.id), "name": entity.matrix_profile.name}
            if entity.matrix_profile
            else None
        ),
        "metadata": entity.metadata or {},
        "created_at": entity.created_at.isoformat() if entity.created_at else None,
        "updated_at": entity.updated_at.isoformat() if entity.updated_at else None,
        "invite": latest_invite_payload(entity),
        "expedient": (
            {
                "id": str(expedient.id),
                "status": expedient.status,
                "vulnerable_activity": expedient.vulnerable_activity,
                "semaphore": risk.get("semaphore") or "",
                "diligence_level": risk.get("diligence_level") or None,
                "recommended_action": risk.get("recommended_action") or "",
                "reasons": _risk_reasons(risk),
            }
            if expedient
            else None
        ),
    }


def _parse_json_body(request):
    try:
        payload = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return None, JsonResponse({"error": "Invalid JSON body"}, status=400)
    if not isinstance(payload, dict):
        return None, JsonResponse({"error": "Invalid JSON body"}, status=400)
    return payload, None


def _org_or_404(request):
    org = get_pld_organization_for_user(request.user)
    if org is None:
        return None, JsonResponse(
            {"error": "PLD is not enabled for this organization"},
            status=404,
        )
    return org, None


def _is_org_owner(request, org) -> bool:
    return org.owner_id == request.user.id


def _owner_only(request, org):
    if _is_org_owner(request, org):
        return None
    return JsonResponse({"error": "owner-only"}, status=403)


def _matrix_profile_choice(org, raw):
    if not raw:
        return None, None
    try:
        return PLDMatrixProfile.objects.get(pk=raw, organization=org), None
    except (PLDMatrixProfile.DoesNotExist, ValidationError, ValueError):
        return None, JsonResponse({"error": "Matrix profile not found"}, status=400)


def _org_entity_or_404(org, entity_id):
    try:
        entity = PLDEntity.objects.prefetch_related(
            "expedients__documents",
            "expedients__signature_request__signers",
            "invites",
        ).get(pk=entity_id, organization=org)
    except (PLDEntity.DoesNotExist, ValidationError, ValueError):
        return None, JsonResponse({"error": "Entity not found"}, status=404)
    return entity, None


def _counterparty_or_404(org, entity_id):
    try:
        entity = PLDEntity.objects.prefetch_related("expedients", "invites").get(
            pk=entity_id,
            organization=org,
        )
    except (PLDEntity.DoesNotExist, ValidationError, ValueError):
        return None, JsonResponse({"error": "Entity not found"}, status=404)
    if entity.relationship is None:
        return None, JsonResponse(
            {"error": "The organization entity cannot be changed here"},
            status=400,
        )
    return entity, None


def _run_or_404(entity: PLDEntity, expedient_id):
    if expedient_id is None:
        return entity.current_expedient(), None
    exp = entity.expedients.filter(pk=expedient_id).first()
    if exp is None:
        return None, JsonResponse({"error": "Expedient not found"}, status=404)
    return exp, None


def _run_payload(entity: PLDEntity, exp: PLDExpedient) -> dict:
    risk = exp.risk_payload if isinstance(exp.risk_payload, dict) else {}
    return {
        "id": str(exp.id),
        "version": exp.version,
        "status": exp.status,
        "created_at": exp.created_at.isoformat(),
        "completed_at": exp.completed_at.isoformat() if exp.completed_at else None,
        "semaphore": risk.get("semaphore") or "",
        "recommended_action": risk.get("recommended_action") or "",
        "matrix": _matrix_brief(entity, exp),
        "files": _entity_files(exp),
    }


def _send_invite(request, org, entity: PLDEntity):
    if not (entity.email or "").strip():
        return JsonResponse({"error": "email is required"}, status=400)
    try:
        invite, raw_token = create_or_rotate_pending_invite(
            entity=entity,
            invited_by=request.user,
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    signup_url = f"{_frontend_base_url(request)}/signup?pld_invite={raw_token}"
    try:
        send_pld_invite_email(
            invite_email=invite.email,
            organization_name=org.name,
            signup_url=signup_url,
            person_type=entity.person_type,
        )
    except Exception:
        return JsonResponse({"error": "Failed to send invite email"}, status=500)
    return None


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityListView(View):
    """List and create PLD counterparties for the user's PLD-enabled organization."""

    def get(self, request, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entities = (
            PLDEntity.objects.filter(organization=org)
            .select_related("matrix_profile", "organization")
            .prefetch_related("expedients", "invites")
            .order_by("-updated_at")
        )
        return JsonResponse(
            {"results": [_entity_payload(entity) for entity in entities]},
            status=200,
        )

    def post(self, request, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        payload, err = _parse_json_body(request)
        if err:
            return err

        person_type = payload.get("person_type")
        relationship = payload.get("relationship")
        metadata = payload.get("metadata") or {}
        email = str(payload.get("email") or "").strip().lower()
        ppe_screening_enabled = payload.get("ppe_screening_enabled") is True
        if person_type not in PLDPersonType.values:
            return JsonResponse({"error": "Invalid person_type"}, status=400)
        if relationship not in PLDRelationship.values:
            return JsonResponse(
                {"error": "relationship is required (cliente, proveedor, or ambos)"},
                status=400,
            )
        if not isinstance(metadata, dict):
            return JsonResponse({"error": "metadata must be an object"}, status=400)
        if not email:
            return JsonResponse({"error": "email is required"}, status=400)
        try:
            validate_email(email)
        except ValidationError:
            return JsonResponse({"error": "Invalid email"}, status=400)
        if "matrix_profile_id" in payload:
            matrix_profile, err = _matrix_profile_choice(
                org, payload.get("matrix_profile_id")
            )
            if err:
                return err
        else:
            matrix_profile = PLDMatrixProfile.objects.filter(
                organization=org, is_default=True
            ).first()

        try:
            with transaction.atomic():
                entity = PLDEntity(
                    organization=org,
                    person_type=person_type,
                    relationship=relationship,
                    email=email,
                    ppe_screening_enabled=ppe_screening_enabled,
                    matrix_profile=matrix_profile,
                    metadata=metadata,
                )
                entity.save()
                PLDExpedient.objects.create(
                    organization=org,
                    entity=entity,
                    status=PLDExpedientStatus.DATA_COLLECTION,
                )
        except ValidationError as exc:
            return JsonResponse(
                {"error": getattr(exc, "message_dict", None) or str(exc)},
                status=400,
            )

        entity = PLDEntity.objects.prefetch_related("expedients", "invites").get(
            pk=entity.pk
        )
        return JsonResponse(_entity_payload(entity), status=201)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityDetailView(View):
    def get(self, request, entity_id, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _org_entity_or_404(org, entity_id)
        if err:
            return err
        return JsonResponse(_entity_progress(entity), status=200)

    def patch(self, request, entity_id, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _org_entity_or_404(org, entity_id)
        if err:
            return err
        payload, err = _parse_json_body(request)
        if err:
            return err
        from api.compliance.cfdi.views import assign_entity_rfc, assign_organization_rfc

        update_fields = ["updated_at"]
        if "operations_requested" in payload:
            entity.operations_requested = payload.get("operations_requested") is True
            update_fields.append("operations_requested")
        if "rfc" in payload:
            previous_metadata = entity.metadata
            err = assign_entity_rfc(
                entity,
                str(payload.get("rfc") or ""),
                request.user,
                payload.get("rfc_change_confirmed") is True,
                str(payload.get("rfc_change_reason") or ""),
            )
            if err:
                return err
            if entity.metadata is not previous_metadata:
                update_fields.append("metadata")
        if "organization_rfc" in payload:
            err = assign_organization_rfc(
                org,
                request.user,
                str(payload.get("organization_rfc") or ""),
                payload.get("rfc_change_confirmed") is True,
                str(payload.get("rfc_change_reason") or ""),
            )
            if err:
                return err
        if "matrix_profile_id" in payload:
            matrix_profile, err = _matrix_profile_choice(
                org, payload.get("matrix_profile_id")
            )
            if err:
                return err
            exp = entity.current_expedient()
            if exp and exp.status in PLD_CLOSED_STATUSES:
                return JsonResponse({"error": "expedient-closed"}, status=409)
            entity.matrix_profile = matrix_profile
            update_fields.append("matrix_profile")
        if len(update_fields) > 1:
            entity.save(update_fields=update_fields)
        entity = PLDEntity.objects.prefetch_related("expedients", "invites").get(
            pk=entity.pk
        )
        return JsonResponse(_entity_payload(entity), status=200)

    def delete(self, request, entity_id, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _counterparty_or_404(org, entity_id)
        if err:
            return err
        entity.delete()
        return JsonResponse({"ok": True}, status=200)


def _matrix_payload(request, org) -> dict:
    return {
        "rows": matrix_rows(),
        "profiles": [
            profile_payload(profile)
            for profile in PLDMatrixProfile.objects.filter(organization=org)
        ],
        "can_edit": _is_org_owner(request, org),
    }


def _save_profile(profile: PLDMatrixProfile, payload: dict):
    if "name" in payload:
        profile.name = str(payload.get("name") or "").strip()[:120]
    if not profile.name:
        return JsonResponse({"error": "name-required"}, status=400)
    if "points" in payload:
        try:
            profile.points = clean_points(payload.get("points"))
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
    if "is_default" in payload:
        profile.is_default = payload.get("is_default") is True
    duplicate = PLDMatrixProfile.objects.filter(
        organization=profile.organization, name__iexact=profile.name
    ).exclude(pk=profile.pk)
    if duplicate.exists():
        return JsonResponse({"error": "name-taken"}, status=409)
    with transaction.atomic():
        if profile.is_default:
            PLDMatrixProfile.objects.filter(
                organization=profile.organization, is_default=True
            ).exclude(pk=profile.pk).update(is_default=False)
        profile.save()
    return None


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDMatrixView(View):
    def get(self, request, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        return JsonResponse(_matrix_payload(request, org), status=200)

    def post(self, request, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        err = _owner_only(request, org)
        if err:
            return err
        payload, err = _parse_json_body(request)
        if err:
            return err
        profile = PLDMatrixProfile(organization=org, points=base_points())
        err = _save_profile(profile, payload)
        if err:
            return err
        return JsonResponse(_matrix_payload(request, org), status=201)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDMatrixProfileDetailView(View):
    def _profile(self, request, profile_id):
        org, err = _org_or_404(request)
        if err:
            return None, None, err
        err = _owner_only(request, org)
        if err:
            return None, None, err
        try:
            profile = PLDMatrixProfile.objects.get(pk=profile_id, organization=org)
        except (PLDMatrixProfile.DoesNotExist, ValidationError, ValueError):
            return None, None, JsonResponse({"error": "Matrix profile not found"}, status=404)
        return org, profile, None

    def patch(self, request, profile_id, *args, **kwargs):
        org, profile, err = self._profile(request, profile_id)
        if err:
            return err
        payload, err = _parse_json_body(request)
        if err:
            return err
        err = _save_profile(profile, payload)
        if err:
            return err
        return JsonResponse(_matrix_payload(request, org), status=200)

    def delete(self, request, profile_id, *args, **kwargs):
        org, profile, err = self._profile(request, profile_id)
        if err:
            return err
        profile.delete()
        return JsonResponse(_matrix_payload(request, org), status=200)


def _refresh_screening_risk(entity: PLDEntity, exp: PLDExpedient) -> None:
    from django.utils import timezone

    from api.compliance.risk.evaluate import evaluate_risk_gate

    previous = exp.risk_payload if isinstance(exp.risk_payload, dict) else {}
    risk = evaluate_risk_gate(entity, exp).model_dump(mode="json")
    for key in ("packet_generation", "clarification_text"):
        if previous.get(key):
            risk[key] = previous[key]
    exp.risk_payload = risk
    exp.risk_status = PLDExpedient.PrequalificationStatus.SUCCEEDED
    exp.risked_at = timezone.now()
    exp.save(
        update_fields=[
            "screening_payload",
            "risk_payload",
            "risk_status",
            "risked_at",
            "updated_at",
        ]
    )


def _review_text(payload: dict, key: str):
    text = str(payload.get(key) or "").strip()
    if len(text) > MAX_REVIEW_MESSAGE:
        return None, JsonResponse({"error": f"{key}-too-long"}, status=400)
    return text, None


def _entity_in_review(org, entity_id):
    try:
        entity = PLDEntity.objects.prefetch_related(
            "expedients__documents",
            "expedients__signature_request__signers",
        ).get(pk=entity_id, organization=org)
    except (PLDEntity.DoesNotExist, ValidationError, ValueError):
        return None, None, JsonResponse({"error": "Entity not found"}, status=404)
    exp = entity.current_expedient()
    payload = exp.screening_payload if exp and isinstance(exp.screening_payload, dict) else {}
    if payload.get("verdict") != "human_review":
        return None, None, JsonResponse({"error": "not in review"}, status=409)
    return entity, exp, None


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDScreeningApprovalView(View):
    def post(self, request, entity_id, *args, **kwargs):
        from api.compliance.packet import queue_signature_after_steps
        from api.compliance.screening.review import record_review

        org, err = _org_or_404(request)
        if err:
            return err
        payload, err = _parse_json_body(request)
        if err:
            return err
        comment, err = _review_text(payload, "comment")
        if err:
            return err
        entity, exp, err = _entity_in_review(org, entity_id)
        if err:
            return err
        exp.screening_payload = {**exp.screening_payload, "verdict": "clear"}
        _refresh_screening_risk(entity, exp)
        record_review(exp, request.user, "approved", comment)
        queue_signature_after_steps(entity)
        return JsonResponse(_entity_progress(entity), status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDScreeningInfoRequestView(View):
    def post(self, request, entity_id, *args, **kwargs):
        from api.compliance.screening.review import (
            email_information_request,
            request_more_information,
        )

        org, err = _org_or_404(request)
        if err:
            return err
        payload, err = _parse_json_body(request)
        if err:
            return err
        message, err = _review_text(payload, "message")
        if err:
            return err
        if not message:
            return JsonResponse({"error": "message is required"}, status=400)
        entity, exp, err = _entity_in_review(org, entity_id)
        if err:
            return err
        if not (entity.email or "").strip():
            return JsonResponse({"error": "email is required"}, status=400)
        if exp.status != PLDExpedientStatus.CROSS_REFERENCE:
            return JsonResponse({"error": "not in cross reference"}, status=409)
        try:
            with transaction.atomic():
                request_more_information(exp, request.user, message)
                _refresh_screening_risk(entity, exp)
                email_information_request(
                    to=entity.email,
                    organization_name=org.name,
                    counterparty_name=entity_display_name(entity),
                    message=message,
                    expedient_url=f"{_frontend_base_url(request)}/pld/expediente",
                )
        except Exception:
            logger.exception("Failed to request more information for %s", entity.id)
            return JsonResponse({"error": "Failed to send email"}, status=500)
        return JsonResponse(_entity_progress(entity), status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityPPEScreeningView(View):
    def post(self, request, entity_id, *args, **kwargs):
        from api.compliance.tasks import screen_ppe_pld_expedient

        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _org_entity_or_404(org, entity_id)
        if err:
            return err
        exp = entity.current_expedient()
        if entity.ppe_screening_enabled:
            return JsonResponse(_entity_progress(entity), status=200)
        if _signature_state(exp)["status"]:
            return JsonResponse({"error": "signature-sent"}, status=409)
        entity.ppe_screening_enabled = True
        entity.save(update_fields=["ppe_screening_enabled", "updated_at"])
        if exp and exp.screening_status:
            exp.ppe_status = PLDExpedient.PrequalificationStatus.PENDING
            exp.save(update_fields=["ppe_status", "updated_at"])
            screen_ppe_pld_expedient.delay(str(exp.id))
        return JsonResponse(_entity_progress(entity), status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityInviteView(View):
    def post(self, request, entity_id, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _counterparty_or_404(org, entity_id)
        if err:
            return err
        err = _send_invite(request, org, entity)
        if err:
            return err

        entity = PLDEntity.objects.prefetch_related("expedients", "invites").get(
            pk=entity.pk
        )
        return JsonResponse(_entity_payload(entity), status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityExpedientListView(View):
    def get(self, request, entity_id, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _org_entity_or_404(org, entity_id)
        if err:
            return err
        runs = entity.expedients.prefetch_related("documents").order_by("-version")
        return JsonResponse(
            {"results": [_run_payload(entity, exp) for exp in runs]},
            status=200,
        )

    def post(self, request, entity_id, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _org_entity_or_404(org, entity_id)
        if err:
            return err
        try:
            start_new_run(entity)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=409)
        if entity.relationship is not None:
            err = _send_invite(request, org, entity)
            if err:
                return err
        entity = PLDEntity.objects.prefetch_related("expedients", "invites").get(
            pk=entity.pk
        )
        return JsonResponse(_entity_payload(entity), status=201)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDStartProcessView(View):
    def post(self, request, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err

        with transaction.atomic():
            entity = (
                PLDEntity.objects.select_for_update()
                .filter(organization=org, relationship__isnull=True)
                .first()
            )
            if entity is None:
                entity = PLDEntity(
                    organization=org,
                    person_type=PLDPersonType.PERSONA_MORAL,
                    relationship=None,
                    user=request.user,
                    email="",
                    metadata={"legal_name": org.name},
                )
                entity.save()
            elif entity.user_id != request.user.id:
                entity.user = request.user
                entity.save(update_fields=["user", "updated_at"])
            if entity.current_expedient() is None:
                PLDExpedient.objects.create(
                    organization=org,
                    entity=entity,
                    status=PLDExpedientStatus.DATA_COLLECTION,
                )
        return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)


@method_decorator(csrf_exempt, name="dispatch")
class PLDInvitePublicView(View):
    """Unauthenticated lookup for /signup?pld_invite= and existing-user accept."""

    def get(self, request, *args, **kwargs):
        raw = (request.GET.get("token") or "").strip()
        invite = PLDInvite.lookup_by_raw_token(raw)
        if not invite:
            return JsonResponse(
                {"invite_valid": False, "error": "invalid-or-expired-invite"},
                status=400,
            )
        payload = public_invite_payload(invite)
        status_code = 200 if payload.get("invite_valid") or payload.get(
            "email_already_registered"
        ) else 400
        return JsonResponse(payload, status=status_code)

    def post(self, request, *args, **kwargs):
        payload, err = _parse_json_body(request)
        if err:
            return err
        raw = str(payload.get("token") or "").strip()
        password = payload.get("password") or ""
        confirm = payload.get("confirm_password") or ""
        if not password or len(password) < 8:
            return JsonResponse({"error": "password-too-short"}, status=400)
        if password != confirm:
            return JsonResponse({"error": "passwords-do-not-match"}, status=400)

        invite = PLDInvite.lookup_by_raw_token(raw)
        if not invite:
            return JsonResponse({"error": "invalid-or-expired-invite"}, status=400)
        invite.mark_expired_if_needed()
        invite.refresh_from_db()
        if invite.status != PLDInvite.Status.PENDING or invite.is_invite_expired():
            return JsonResponse({"error": "invalid-or-expired-invite"}, status=400)
        if User.objects.filter(email__iexact=invite.email).exists():
            return JsonResponse({"error": "email-already-registered"}, status=400)

        from django.contrib.auth.password_validation import validate_password

        try:
            validate_password(password)
        except ValidationError as exc:
            return JsonResponse({"error": list(exc.messages)}, status=400)

        with transaction.atomic():
            locked = PLDInvite.objects.select_for_update().select_related("entity").get(
                pk=invite.pk
            )
            if locked.status != PLDInvite.Status.PENDING:
                return JsonResponse({"error": "invalid-or-expired-invite"}, status=400)
            user = register_user_from_pld_invite(locked, password)
            accept_pld_invite(invite=locked, user=user)

        return JsonResponse({"message": "User created successfully"}, status=201)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDInviteAcceptView(View):
    def post(self, request, *args, **kwargs):
        payload, err = _parse_json_body(request)
        if err:
            return err
        raw = str(payload.get("token") or "").strip()
        invite = PLDInvite.lookup_by_raw_token(raw)
        if not invite:
            return JsonResponse({"error": "invalid-or-expired-invite"}, status=400)
        invite.mark_expired_if_needed()
        invite.refresh_from_db()
        if invite.status != PLDInvite.Status.PENDING or invite.is_invite_expired():
            return JsonResponse({"error": "invalid-or-expired-invite"}, status=400)
        try:
            with transaction.atomic():
                locked = PLDInvite.objects.select_for_update().select_related(
                    "entity"
                ).get(pk=invite.pk)
                if locked.status != PLDInvite.Status.PENDING:
                    return JsonResponse(
                        {"error": "invalid-or-expired-invite"}, status=400
                    )
                accept_pld_invite(invite=locked, user=request.user)
        except ValueError:
            return JsonResponse({"error": "email-mismatch"}, status=403)
        return JsonResponse({"ok": True}, status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class MyPLDExpedientView(View):
    def get(self, request, *args, **kwargs):
        entities = (
            PLDEntity.objects.filter(user=request.user)
            .select_related("organization")
            .prefetch_related(
                "expedients",
                "expedients__documents",
                "expedients__clarification_requests",
                "expedients__signature_request",
                "expedients__signature_request__signers",
            )
            .order_by("-updated_at")
        )
        return JsonResponse(
            {"results": [_my_expedient_row(entity) for entity in entities]},
            status=200,
        )


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class MyPLDExpedientDetailView(View):
    """Invitee updates identification data on their own counterparty entity."""

    def patch(self, request, entity_id, *args, **kwargs):
        from api.compliance.pld_metadata import (
            identification_is_complete,
            normalize_pld_entity_metadata,
        )

        try:
            entity = PLDEntity.objects.select_related("organization").get(
                pk=entity_id,
                user=request.user,
            )
        except (PLDEntity.DoesNotExist, ValidationError, ValueError):
            return JsonResponse({"error": "Entity not found"}, status=404)

        payload, err = _parse_json_body(request)
        if err:
            return err
        if payload.get("action") == "skip_operations":
            if entity.relationship is None or not entity.operations_requested:
                return JsonResponse({"error": "operations-not-requested"}, status=403)
            entity.operations_skipped = True
            entity.save(update_fields=["operations_skipped", "updated_at"])
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
        if payload.get("action") == "reset_expedient":
            exp = entity.current_expedient()
            if not exp:
                return JsonResponse({"error": "expedient-not-found"}, status=400)
            if exp.status in PLD_CLOSED_STATUSES:
                return JsonResponse({"error": "expedient-closed"}, status=409)
            _reset_invitee_expedient(entity)
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
        if payload.get("action") == "start_new_run":
            try:
                start_new_run(entity)
            except ValueError as exc:
                return JsonResponse({"error": str(exc)}, status=409)
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
        if payload.get("action") == "regenerate_packet":
            exp = entity.current_expedient()
            if not exp:
                return JsonResponse({"error": "expedient-not-found"}, status=400)
            from api.compliance.packet.dispatch import _mark_packet_generation
            from api.compliance.tasks import regenerate_pld_packet

            _mark_packet_generation(exp, "writing")
            regenerate_pld_packet.delay(str(exp.id))
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
        if payload.get("action") == "rerun_prequalification":
            from api.compliance.pld_document_slots import (
                required_slots_extraction_ready,
            )
            from api.compliance.tasks import prequalify_pld_expedient

            entity = (
                PLDEntity.objects.select_related("organization")
                .prefetch_related("expedients", "expedients__documents")
                .get(pk=entity.pk)
            )
            ready, reason = required_slots_extraction_ready(entity)
            if not ready:
                return JsonResponse({"error": reason}, status=400)
            exp = entity.current_expedient()
            if not exp:
                return JsonResponse({"error": "expedient-not-found"}, status=400)
            if (
                exp.prequalification_status
                and exp.prequalification_status != PLDExpedient.PrequalificationStatus.FAILED
            ):
                return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
            if exp.status in {
                PLDExpedientStatus.WAITING_SIGN,
                PLDExpedientStatus.SIGNED,
                PLDExpedientStatus.DELIVERED,
            }:
                return JsonResponse({"error": "expedient-locked"}, status=400)
            from api.compliance.clarifications import replace_open_requests
            from api.compliance.models import PLDClarificationRequest

            replace_open_requests(
                exp, PLDClarificationRequest.Stage.IDENTIFICATION, []
            )
            if exp.status == PLDExpedientStatus.CROSS_REFERENCE:
                replace_open_requests(
                    exp, PLDClarificationRequest.Stage.SCREENING, []
                )
                exp.screening_status = PLDExpedient.PrequalificationStatus.PENDING
                exp.save(update_fields=["screening_status", "updated_at"])
                from api.compliance.tasks import screen_pld_expedient

                screen_pld_expedient.delay(str(exp.id))
                return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
            exp.prequalification_status = PLDExpedient.PrequalificationStatus.PENDING
            exp.save(update_fields=["prequalification_status", "updated_at"])
            prequalify_pld_expedient.delay(str(exp.id))
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
        if payload.get("action") == "rerun_ppe":
            if not entity.ppe_screening_enabled:
                return JsonResponse({"error": "ppe-disabled"}, status=400)
            exp = entity.current_expedient()
            if not exp:
                return JsonResponse({"error": "expedient-not-found"}, status=400)
            if exp.ppe_status == PLDExpedient.PrequalificationStatus.PENDING:
                return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
            if exp.ppe_status != PLDExpedient.PrequalificationStatus.FAILED:
                return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
            exp.ppe_status = PLDExpedient.PrequalificationStatus.PENDING
            exp.save(update_fields=["ppe_status", "updated_at"])
            from api.compliance.tasks import screen_ppe_pld_expedient

            screen_ppe_pld_expedient.delay(str(exp.id))
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
        if payload.get("action") == "confirm_documents":
            from api.compliance.pld_document_slots import (
                required_slots_extraction_ready,
            )

            entity = (
                PLDEntity.objects.select_related("organization")
                .prefetch_related(
                    "expedients",
                    "expedients__documents",
                    "expedients__clarification_requests",
                    "expedients__signature_request",
                    "expedients__signature_request__signers",
                )
                .get(pk=entity.pk)
            )
            ready, reason = required_slots_extraction_ready(entity)
            if not ready:
                return JsonResponse({"error": reason}, status=400)
            exp = entity.current_expedient()
            if not exp:
                return JsonResponse({"error": "expedient-not-found"}, status=400)
            if exp.prequalification_status != PLDExpedient.PrequalificationStatus.SUCCEEDED:
                return JsonResponse({"error": "prequalification-pending"}, status=400)
            prequal = (
                exp.prequalification_payload
                if isinstance(exp.prequalification_payload, dict)
                else {}
            )
            if prequal.get("verdict") != "ready_for_list_screening":
                return JsonResponse({"error": "prequalification-not-ready"}, status=400)
            from api.compliance.clarifications import has_open_requests
            from api.compliance.models import PLDClarificationRequest

            if has_open_requests(exp, PLDClarificationRequest.Stage.IDENTIFICATION):
                return JsonResponse({"error": "clarification-pending"}, status=400)
            if payload.get("truthfulness_accepted") is not True:
                return JsonResponse({"error": "consent-required"}, status=400)
            meta = dict(entity.metadata) if isinstance(entity.metadata, dict) else {}
            meta["truthfulness_accepted"] = True
            try:
                entity.metadata = normalize_pld_entity_metadata(
                    entity.person_type, meta
                )
            except ValueError as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            entity.save(update_fields=["metadata", "updated_at"])
            if exp.status in {
                PLDExpedientStatus.DATA_COLLECTION,
                PLDExpedientStatus.DOCUMENT_COLLECTION,
                PLDExpedientStatus.ACTION_REQUIRED,
            }:
                exp.status = PLDExpedientStatus.CROSS_REFERENCE
                exp.screening_status = PLDExpedient.PrequalificationStatus.PENDING
                exp.save(
                    update_fields=["status", "screening_status", "updated_at"]
                )
                from api.compliance.tasks import screen_pld_expedient

                screen_pld_expedient.delay(str(exp.id))
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
        if payload.get("action") == "answer_clarification":
            from api.compliance.clarifications import set_text_review
            from api.compliance.models import PLDClarificationRequest

            request_id = payload.get("request_id")
            text_answer = str(payload.get("text") or "").strip()
            if not request_id:
                return JsonResponse({"error": "request_id is required"}, status=400)
            exp = entity.current_expedient()
            if not exp:
                return JsonResponse({"error": "expedient-not-found"}, status=400)
            try:
                item = PLDClarificationRequest.objects.get(
                    pk=request_id, expedient=exp
                )
            except (PLDClarificationRequest.DoesNotExist, ValidationError, ValueError):
                return JsonResponse({"error": "request-not-found"}, status=404)
            if item.status != PLDClarificationRequest.Status.OPEN:
                return JsonResponse({"error": "request-not-open"}, status=400)
            if item.answer_type == PLDClarificationRequest.AnswerType.DOCUMENT:
                return JsonResponse({"error": "document-required"}, status=400)
            if not text_answer:
                return JsonResponse({"error": "text is required"}, status=400)
            item.text_answer = text_answer[:4000]
            item.save(update_fields=["text_answer", "updated_at"])
            set_text_review(exp, item.id, "reviewing")
            from api.compliance.tasks import settle_pld_clarifications

            settle_pld_clarifications.delay(str(exp.id))
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
        if payload.get("action") == "save_risk_declarations":
            meta = dict(entity.metadata) if isinstance(entity.metadata, dict) else {}
            for key in (
                "declares_pep",
                "partners_pep",
                "partners_pep_names",
                "third_party_payments",
                "foreign_operations",
                "foreign_countries",
            ):
                if key in payload:
                    meta[key] = payload.get(key)
            try:
                entity.metadata = normalize_pld_entity_metadata(
                    entity.person_type, meta
                )
                entity.save(update_fields=["metadata", "updated_at"])
            except ValueError as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            from api.compliance.packet import queue_signature_after_steps

            queue_signature_after_steps(entity)
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)
        if payload.get("action") == "finish_notice_invoices":
            meta = dict(entity.metadata) if isinstance(entity.metadata, dict) else {}
            meta["notice_invoices_done"] = True
            try:
                entity.metadata = normalize_pld_entity_metadata(
                    entity.person_type, meta
                )
                entity.save(update_fields=["metadata", "updated_at"])
            except ValueError as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            from api.compliance.packet import queue_signature_after_steps

            queue_signature_after_steps(entity)
            return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)

        metadata = payload.get("metadata")
        if not isinstance(metadata, dict):
            return JsonResponse({"error": "metadata must be an object"}, status=400)
        old = entity.metadata if isinstance(entity.metadata, dict) else {}
        for key in (
            "truthfulness_accepted",
            "declares_pep",
            "partners_pep",
            "partners_pep_names",
            "third_party_payments",
            "foreign_operations",
            "foreign_countries",
            "notice_invoices_done",
            "vulnerable_activity_fraction",
        ):
            if key not in metadata and key in old:
                metadata[key] = old[key]
        try:
            entity.metadata = normalize_pld_entity_metadata(
                entity.person_type, metadata
            )
            entity.save(update_fields=["metadata", "updated_at"])
        except ValidationError as exc:
            return JsonResponse(
                {"error": getattr(exc, "message_dict", None) or str(exc)},
                status=400,
            )
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)

        if identification_is_complete(entity.person_type, entity.metadata):
            _advance_expedient_to_document_collection(entity)
        return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)

    def get(self, request, entity_id, *args, **kwargs):
        try:
            entity = PLDEntity.objects.select_related("organization").get(
                pk=entity_id,
                user=request.user,
            )
        except (PLDEntity.DoesNotExist, ValidationError, ValueError):
            return JsonResponse({"error": "Entity not found"}, status=404)
        return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)


def _invitee_prequalification(exp: PLDExpedient) -> dict:
    raw = exp.prequalification_payload if isinstance(exp.prequalification_payload, dict) else {}
    findings = raw.get("findings") if isinstance(raw.get("findings"), list) else []
    debug_findings = []
    for item in findings:
        if not isinstance(item, dict):
            continue
        debug_findings.append(
            {
                "code": item.get("code") or "",
                "severity": item.get("severity") or "",
                "target": item.get("target") or "",
                "summary": item.get("summary") or "",
                "evidence": item.get("evidence") or "",
                "source_ids": item.get("source_ids")
                if isinstance(item.get("source_ids"), list)
                else [],
            }
        )
    return {
        "verdict": raw.get("verdict") or "",
        "summary": raw.get("summary") or "",
        "debug": {"findings": debug_findings},
    }


def _screening_searches(payload: dict, subjects: list[dict] | None = None) -> list[dict]:
    from api.compliance.screening.subjects import subject_for_terms

    searches = payload.get("searches") if isinstance(payload.get("searches"), list) else []
    rows = []
    for row in searches:
        if not isinstance(row, dict):
            continue
        results = row.get("results") if isinstance(row.get("results"), list) else []
        terms = row.get("terms") if isinstance(row.get("terms"), list) else []
        rows.append(
            {
                "terms": terms,
                "subject": subject_for_terms(subjects, terms) if subjects else None,
                "lists": row.get("lists") if isinstance(row.get("lists"), list) else [],
                "hit_count": int(row.get("hit_count") or 0),
                "checked_at": str(row.get("checked_at") or ""),
                "results": [
                    {
                        "list_slug": str(item.get("list_slug") or ""),
                        "list_name": str(item.get("list_name") or ""),
                        "hit_count": int(item.get("hit_count") or 0),
                    }
                    for item in results
                    if isinstance(item, dict)
                ],
            }
        )
    return rows


def _invitee_screening(exp: PLDExpedient) -> dict:
    raw = exp.screening_payload if isinstance(exp.screening_payload, dict) else {}
    risk = exp.risk_payload if isinstance(exp.risk_payload, dict) else {}
    summary = str(risk.get("invitee_summary") or "").strip() or str(
        raw.get("summary") or ""
    )
    checks = raw.get("checks") if isinstance(raw.get("checks"), list) else []
    return {
        "summary": summary,
        "checks": [
            {
                "role": str(row.get("role") or ""),
                "name": str(row.get("name") or ""),
                "rfc": str(row.get("rfc") or ""),
                "hit_count": int(row.get("hit_count") or 0),
            }
            for row in checks
            if isinstance(row, dict) and row.get("rfc")
        ],
        "searches": _screening_searches(raw),
        "review_pending": raw.get("verdict") == "human_review",
    }


def _invitee_ppe(exp: PLDExpedient) -> dict:
    raw = exp.ppe_payload if isinstance(exp.ppe_payload, dict) else {}
    checks = raw.get("checks") if isinstance(raw.get("checks"), list) else []
    rows = []
    for row in checks:
        if not isinstance(row, dict):
            continue
        hits = row.get("hits") if isinstance(row.get("hits"), list) else []
        top = hits[0] if hits and isinstance(hits[0], dict) else {}
        rows.append(
            {
                "role": str(row.get("role") or ""),
                "name": str(row.get("name") or ""),
                "hit_count": int(row.get("hit_count") or 0),
                "top_caption": str(top.get("caption") or ""),
            }
        )
    return {"checks": rows}


def _packet_status(exp: PLDExpedient) -> str:
    risk = exp.risk_payload if isinstance(exp.risk_payload, dict) else {}
    state = str(risk.get("packet_generation") or "")
    if state == "writing":
        return "writing"
    if exp.packet_file or exp.signed_packet:
        return "ready"
    if state == "failed":
        return "failed"
    return ""


def _invitee_signing(exp: PLDExpedient, entity: PLDEntity) -> dict | None:
    from api.compliance.packet import invitee_signing_payload

    return invitee_signing_payload(exp, entity)


def _invitee_vulnerable_activity(entity: PLDEntity) -> dict | None:
    from api.compliance.risk.activities import resolve_vulnerable_activity

    return resolve_vulnerable_activity(entity)


def _invitee_vulnerable_guess(entity: PLDEntity) -> dict | None:
    from api.compliance.risk.activities import guess_vulnerable_activity

    return guess_vulnerable_activity(entity)


def _invitee_vulnerable_catalog() -> list[dict]:
    from api.compliance.risk.activities import catalog_vulnerable_activities

    return catalog_vulnerable_activities()


def _my_expedient_row(entity: PLDEntity) -> dict:
    from api.compliance.cfdi.totals import operations_payload
    from api.compliance.clarifications import serialize_request, text_reviews
    from api.compliance.pld_document_slots import document_slots_for_entity

    from api.compliance.risk.activities import invoice_notice_check

    exp = entity.current_expedient()
    activity = _invitee_vulnerable_activity(entity)
    uploaded = {}
    if exp:
        for doc in exp.documents.all():
            uploaded[doc.slot_key] = _document_payload(doc)
            if doc.document_kind == "cfdi":
                uploaded[doc.slot_key]["notice_check"] = invoice_notice_check(
                    activity, doc.extracted_payload
                )
    slots = []
    for slot in document_slots_for_entity(entity):
        slots.append({**slot, "document": uploaded.get(slot["slot_key"])})
    requests = []
    if exp:
        reviews = text_reviews(exp)
        for item in exp.clarification_requests.all():
            requests.append(serialize_request(item, uploaded, reviews))
    return {
        "id": str(entity.id),
        "name": entity_display_name(entity),
        "organization_name": entity.organization.name,
        "person_type": entity.person_type,
        "relationship": entity.relationship,
        "email": entity.email or "",
        "ppe_screening_enabled": bool(entity.ppe_screening_enabled),
        "operations_requested": bool(entity.operations_requested),
        "operations_skipped": bool(entity.operations_skipped),
        "metadata": entity.metadata if isinstance(entity.metadata, dict) else {},
        "expedient": (
            {
                "id": str(exp.id),
                "status": exp.status,
                "prequalification_status": exp.prequalification_status or "",
                "prequalified_at": (
                    exp.prequalified_at.isoformat() if exp.prequalified_at else None
                ),
                "prequalification": _invitee_prequalification(exp),
                "screening_status": exp.screening_status or "",
                "screened_at": exp.screened_at.isoformat() if exp.screened_at else None,
                "screening": _invitee_screening(exp),
                "ppe_status": exp.ppe_status or "",
                "ppe_screened_at": (
                    exp.ppe_screened_at.isoformat() if exp.ppe_screened_at else None
                ),
                "ppe": _invitee_ppe(exp),
                "matrix": score_run_matrix(entity, exp),
                "signing": _invitee_signing(exp, entity),
                "packet_ready": bool(exp.packet_file or exp.signed_packet),
                "packet_status": _packet_status(exp),
            }
            if exp
            else None
        ),
        "runs": [
            _run_payload(entity, run) for run in entity.expedients.order_by("-version")
        ],
        "document_slots": slots,
        "clarification_requests": requests,
        "operations": operations_payload(entity),
        "vulnerable_activity": activity,
        "vulnerable_activity_guess": _invitee_vulnerable_guess(entity),
        "vulnerable_activity_catalog": _invitee_vulnerable_catalog(),
    }


def _reload_my_expedient_row(entity_id) -> dict:
    entity = (
        PLDEntity.objects.select_related("organization")
        .prefetch_related(
            "expedients",
            "expedients__documents",
            "expedients__clarification_requests",
            "expedients__signature_request",
            "expedients__signature_request__signers",
        )
        .get(pk=entity_id)
    )
    return _my_expedient_row(entity)


def _clear_stored_file(field) -> None:
    if not field:
        return
    field.delete(save=False)


def _reset_invitee_expedient(entity: PLDEntity) -> None:
    from api.compliance.pld_metadata import normalize_pld_entity_metadata

    with transaction.atomic():
        entity.metadata = normalize_pld_entity_metadata(entity.person_type, {})
        entity.save(update_fields=["metadata", "updated_at"])
        exp = entity.current_expedient()
        if not exp:
            return
        for doc in list(exp.documents.all()):
            _clear_stored_file(doc.file)
            doc.delete()
        exp.clarification_requests.all().delete()
        _clear_stored_file(exp.packet_file)
        _clear_stored_file(exp.signed_packet)
        _clear_stored_file(exp.signed_packet_xml)
        exp.status = PLDExpedientStatus.DATA_COLLECTION
        exp.started_at = None
        exp.vulnerable_activity = ""
        exp.prequalification_status = ""
        exp.prequalification_payload = {}
        exp.prequalified_at = None
        exp.screening_status = ""
        exp.screening_payload = {}
        exp.screening_reviews = []
        exp.screened_at = None
        exp.ppe_status = ""
        exp.ppe_payload = {}
        exp.ppe_screened_at = None
        exp.risk_status = ""
        exp.risk_payload = {}
        exp.risked_at = None
        exp.packet_generated_at = None
        exp.packet_generation_payload = {}
        exp.signature_request = None
        exp.save()


def _document_payload(doc: PLDExpedientDocument) -> dict:
    return {
        "id": str(doc.id),
        "slot_key": doc.slot_key,
        "document_kind": doc.document_kind,
        "original_filename": doc.original_filename,
        "content_type": doc.content_type,
        "file_size": doc.file_size,
        "file_sha256": doc.file_sha256 or "",
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
        "extraction_status": doc.extraction_status or "",
        "extracted_at": (
            doc.extracted_at.isoformat() if doc.extracted_at else None
        ),
        "extracted_payload": (
            doc.extracted_payload if isinstance(doc.extracted_payload, dict) else {}
        ),
        "extraction_error": doc.extraction_error or "",
        "curp_check": doc.curp_check if isinstance(doc.curp_check, dict) else {},
        "ine_check": doc.ine_check if isinstance(doc.ine_check, dict) else {},
    }


def _advance_expedient_to_document_collection(entity: PLDEntity) -> None:
    exp = entity.current_expedient()
    if not exp or exp.status != PLDExpedientStatus.DATA_COLLECTION:
        return
    exp.status = PLDExpedientStatus.DOCUMENT_COLLECTION
    exp.save(update_fields=["status", "updated_at"])


def _invitee_counterparty_or_404(request, entity_id):
    try:
        entity = (
            PLDEntity.objects.select_related("organization")
            .prefetch_related(
                "expedients",
                "expedients__documents",
                "expedients__clarification_requests",
                "expedients__signature_request",
                "expedients__signature_request__signers",
            )
            .get(pk=entity_id, user=request.user)
        )
    except (PLDEntity.DoesNotExist, ValidationError, ValueError):
        return None, JsonResponse({"error": "Entity not found"}, status=404)
    return entity, None


MAX_PLD_DOCUMENT_BYTES = 50 * 1024 * 1024
_ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".xml", ".zip"}
_ALLOWED_CONTENT_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "application/xml",
    "text/xml",
    "application/zip",
    "application/x-zip-compressed",
}


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class MyPLDExpedientDocumentView(View):
    """Invitee uploads or replaces a file for one checklist slot."""

    def post(self, request, entity_id, *args, **kwargs):
        import os

        entity, err = _invitee_counterparty_or_404(request, entity_id)
        if err:
            return err
        exp = entity.current_expedient()
        if not exp:
            return JsonResponse({"error": "Expedient not found"}, status=404)

        slot_key = (request.POST.get("slot_key") or "").strip()
        uploaded = request.FILES.get("file")
        if not slot_key:
            return JsonResponse({"error": "slot_key is required"}, status=400)
        if not uploaded:
            return JsonResponse({"error": "file is required"}, status=400)

        from api.compliance.clarifications import parse_clarification_slot
        from api.compliance.models import PLDClarificationRequest
        from api.compliance.pld_document_slots import document_slots_for_entity

        slot = next(
            (
                item
                for item in document_slots_for_entity(entity)
                if item["slot_key"] == slot_key
            ),
            None,
        )
        if not slot:
            request_id = parse_clarification_slot(slot_key)
            item = None
            if request_id:
                item = PLDClarificationRequest.objects.filter(
                    pk=request_id, expedient=exp
                ).first()
            if not item or item.status != PLDClarificationRequest.Status.OPEN:
                return JsonResponse({"error": "unknown-slot"}, status=400)
            if item.answer_type == PLDClarificationRequest.AnswerType.TEXT:
                return JsonResponse({"error": "text-required"}, status=400)
            slot = {
                "slot_key": item.slot_key,
                "document_kind": "clarification",
            }

        filename = uploaded.name or "document"
        ext = os.path.splitext(filename)[1].lower()
        content_type = (getattr(uploaded, "content_type", "") or "").lower()
        if ext not in _ALLOWED_EXTENSIONS:
            return JsonResponse({"error": "unsupported-file-type"}, status=400)
        if content_type and content_type not in _ALLOWED_CONTENT_TYPES:
            if content_type != "application/octet-stream":
                return JsonResponse({"error": "unsupported-file-type"}, status=400)
        size = getattr(uploaded, "size", 0) or 0
        if size > MAX_PLD_DOCUMENT_BYTES:
            return JsonResponse({"error": "file-too-large"}, status=400)

        existing = PLDExpedientDocument.objects.filter(
            expedient=exp, slot_key=slot_key
        ).first()
        if existing:
            if existing.file:
                existing.file.delete(save=False)
            doc = existing
        else:
            doc = PLDExpedientDocument(expedient=exp, slot_key=slot_key)
        doc.document_kind = slot["document_kind"]
        doc.original_filename = filename[:255]
        doc.content_type = content_type
        doc.file_size = size
        doc.uploaded_by = request.user
        from api.compliance.document_extraction.meta import sha256_of_uploaded_file

        doc.file_sha256 = sha256_of_uploaded_file(uploaded)
        doc.file.save(filename, uploaded, save=False)
        doc.extraction_status = PLDExpedientDocument.ExtractionStatus.PENDING
        doc.extracted_payload = {}
        doc.extracted_at = None
        doc.extraction_error = ""
        doc.save()
        from api.compliance.tasks import extract_pld_expedient_document

        extract_pld_expedient_document.delay(
            str(doc.id),
            (request.POST.get("language") or "en").strip(),
        )
        return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)


def _packet_page_images(field) -> list[str]:
    import base64

    import fitz

    raw = field.read()
    doc = fitz.open(stream=raw, filetype="pdf")
    pages = []
    try:
        for page in doc:
            pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            encoded = base64.b64encode(pix.tobytes("png")).decode("ascii")
            pages.append(f"data:image/png;base64,{encoded}")
    finally:
        doc.close()
    return pages


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class MyPLDExpedientPacketView(View):
    def get(self, request, entity_id, expedient_id=None, *args, **kwargs):
        entity, err = _invitee_counterparty_or_404(request, entity_id)
        if err:
            return err
        exp, err = _run_or_404(entity, expedient_id)
        if err:
            return err
        field = _packet_field(exp)
        if field and request.GET.get("preview") == "pages":
            return JsonResponse({"pages": _packet_page_images(field)})
        return _packet_response(exp)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityDocumentDownloadView(View):
    def get(self, request, entity_id, document_id, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        try:
            doc = PLDExpedientDocument.objects.get(
                pk=document_id,
                expedient__entity_id=entity_id,
                expedient__organization=org,
            )
        except (PLDExpedientDocument.DoesNotExist, ValidationError, ValueError):
            return JsonResponse({"error": "Document not found"}, status=404)
        if not doc.file:
            return JsonResponse({"error": "Document not found"}, status=404)
        response = FileResponse(
            doc.file.open("rb"),
            as_attachment=True,
            filename=doc.original_filename or doc.file.name.rsplit("/", 1)[-1],
        )
        if doc.content_type:
            response["Content-Type"] = doc.content_type
        return response


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityPacketView(View):
    def get(self, request, entity_id, expedient_id=None, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _org_entity_or_404(org, entity_id)
        if err:
            return err
        exp, err = _run_or_404(entity, expedient_id)
        if err:
            return err
        return _packet_response(exp)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDEntityBundleView(View):
    def get(self, request, entity_id, expedient_id=None, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        entity, err = _org_entity_or_404(org, entity_id)
        if err:
            return err
        exp, err = _run_or_404(entity, expedient_id)
        if err:
            return err
        return _zip_response(
            build_entity_bundle(entity, exp), f"{entity_folder(entity)}.zip"
        )


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PLDOrganizationBundleView(View):
    def get(self, request, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        return _zip_response(build_organization_bundle(org), "expedientes-pld.zip")


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class MyPLDExpedientDocumentDetailView(View):
    def delete(self, request, entity_id, document_id, *args, **kwargs):
        entity, err = _invitee_counterparty_or_404(request, entity_id)
        if err:
            return err
        exp = entity.current_expedient()
        if not exp:
            return JsonResponse({"error": "Expedient not found"}, status=404)
        try:
            doc = PLDExpedientDocument.objects.get(pk=document_id, expedient=exp)
        except (PLDExpedientDocument.DoesNotExist, ValidationError, ValueError):
            return JsonResponse({"error": "Document not found"}, status=404)
        if doc.file:
            doc.file.delete(save=False)
        doc.delete()
        return JsonResponse(_reload_my_expedient_row(entity.pk), status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PostalCodeLookupView(View):
    """Fill address fields from a postal code. Authenticated invitees and operators."""

    def get(self, request, *args, **kwargs):
        import re

        import requests

        from api.compliance.postal_lookup import (
            lookup_postal_code,
            postal_code_is_complete,
        )

        country = (request.GET.get("country") or "MX").strip().upper()
        postal_code = request.GET.get("postal_code") or ""
        if not re.fullmatch(r"[A-Z]{2}", country):
            return JsonResponse({"error": "invalid-country"}, status=400)
        if not postal_code_is_complete(country, postal_code):
            return JsonResponse({"found": False}, status=200)
        try:
            result = lookup_postal_code(country, postal_code)
        except requests.RequestException:
            return JsonResponse({"found": False}, status=200)
        if not result:
            return JsonResponse({"found": False}, status=200)
        return JsonResponse({"found": True, **result}, status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class WatchlistCatalogView(View):
    def get(self, request, *args, **kwargs):
        _, err = _org_or_404(request)
        if err:
            return err
        return JsonResponse({"results": _watchlist_catalog()}, status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class WatchlistUploadView(View):
    def post(self, request, *args, **kwargs):
        _, err = _org_or_404(request)
        if err:
            return err
        return _watchlist_upload(request)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class WatchlistSearchView(View):
    def get(self, request, *args, **kwargs):
        org, err = _org_or_404(request)
        if err:
            return err
        payload, err = _watchlist_search(request, org)
        if err:
            return err
        return JsonResponse(payload, status=200)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class WatchlistRecordsView(View):
    def get(self, request, list_slug: str, *args, **kwargs):
        _, err = _org_or_404(request)
        if err:
            return err
        from api.compliance.watchlists.browse import watchlist_record_page

        try:
            page = int(request.GET.get("page", "1"))
        except ValueError:
            page = 1
        try:
            page_size = int(request.GET.get("page_size", "50"))
        except ValueError:
            page_size = 50
        payload = watchlist_record_page(
            list_slug,
            page=page,
            page_size=page_size,
            query=(request.GET.get("q") or "").strip(),
        )
        if payload is None:
            return JsonResponse({"error": "unknown-list"}, status=404)
        return JsonResponse(payload, status=200)
