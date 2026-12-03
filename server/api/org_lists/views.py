from __future__ import annotations

import json
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from api.authenticate.decorators.token_required import token_required
from api.authenticate.models import Organization
from api.messaging.attachment_access import user_can_access_attachment
from api.messaging.models import MessageAttachment, attachment_display_name
from api.org_lists.access import user_can_manage_org_lists
from api.org_lists.models import OrganizationList, OrganizationListRecord
from api.org_lists.parse import TabularParseError, detect_tabular_format
from api.org_lists.pld import rebuild_pld_documents
from api.org_lists.schemas import PldColumns, parse_list_config
from api.org_lists.suggest import suggest_pld_columns
from api.org_lists.tasks import process_organization_list_import
from api.utils.error_response import error_response

LIST_FROM_ATTACHMENT_ID_KEY = "organization_list_id"
LIST_FROM_ATTACHMENT_ORG_KEY = "organization_list_organization_id"
_FORMAT_EXTENSION = {"csv": ".csv", "xlsx": ".xlsx", "xls": ".xls"}


def _list_to_dict(org_list: OrganizationList, *, include_config: bool = True) -> dict:
    payload = {
        "id": str(org_list.id),
        "organization_id": str(org_list.organization_id),
        "name": org_list.name,
        "description": org_list.description or "",
        "import_status": org_list.import_status,
        "import_error": org_list.import_error or "",
        "record_count": org_list.record_count,
        "original_filename": org_list.original_filename or "",
        "content_type": org_list.content_type or "",
        "file_size": org_list.file_size,
        "is_for_pld": bool((org_list.config or {}).get("is_for_pld")),
        "created_at": org_list.created_at.isoformat() if org_list.created_at else None,
        "updated_at": org_list.updated_at.isoformat() if org_list.updated_at else None,
    }
    if include_config:
        payload["config"] = org_list.config or {}
    return payload


def _record_to_dict(record: OrganizationListRecord) -> dict:
    return {
        "id": str(record.id),
        "position": record.position,
        "data": record.data or {},
    }


def _get_org_or_403(request, org_id: str) -> Organization | JsonResponse:
    try:
        org = Organization.objects.get(id=org_id)
    except (Organization.DoesNotExist, ValueError):
        return JsonResponse({"error": "Organization not found"}, status=404)
    if not user_can_manage_org_lists(request.user, org):
        return JsonResponse({"error": "Forbidden"}, status=403)
    return org


def _get_list_or_404(org: Organization, list_id: str) -> OrganizationList | JsonResponse:
    org_list = OrganizationList.objects.filter(organization=org, id=list_id).first()
    if not org_list:
        return JsonResponse({"error": "List not found"}, status=404)
    return org_list


def _save_upload_file(org_list: OrganizationList, uploaded) -> None:
    name = uploaded.name or "list.csv"
    org_list.original_filename = name
    org_list.file_size = getattr(uploaded, "size", 0) or 0
    org_list.content_type = getattr(uploaded, "content_type", "") or org_list.content_type
    ext = name[name.rfind(".") :] if "." in name else ".csv"
    org_list.file.save(f"{uuid.uuid4()}{ext}", uploaded, save=False)


def _enqueue_import(org_list: OrganizationList) -> None:
    org_list.import_status = OrganizationList.ImportStatus.PENDING
    org_list.import_error = ""
    org_list.save(update_fields=["import_status", "import_error", "updated_at"])
    process_organization_list_import.delay(str(org_list.id))


def _filename_with_format(name: str, fmt: str) -> str:
    cleaned = (name or "list").replace("\\", "/").split("/")[-1].strip() or "list"
    lower = cleaned.lower()
    if lower.endswith((".csv", ".xlsx", ".xls", ".txt")):
        return cleaned[:255]
    ext = _FORMAT_EXTENSION.get(fmt, ".csv")
    return f"{cleaned[: 255 - len(ext)]}{ext}"


def _list_name_from_filename(filename: str) -> str:
    base = filename.rsplit("/", 1)[-1]
    if "." in base:
        base = base.rsplit(".", 1)[0]
    return base.strip()[:255]


def _read_attachment_bytes(att: MessageAttachment) -> bytes:
    field = att.file
    if getattr(field, "_file", None) is not None:
        try:
            field.close()
        except Exception:
            pass
        field._file = None
    with field.open("rb") as handle:
        return handle.read()


def _linked_list_for_attachment(att: MessageAttachment, user) -> OrganizationList | None:
    metadata = att.metadata if isinstance(att.metadata, dict) else {}
    raw_id = metadata.get(LIST_FROM_ATTACHMENT_ID_KEY)
    if not raw_id:
        return None
    org_list = (
        OrganizationList.objects.select_related("organization")
        .filter(id=raw_id)
        .first()
    )
    if not org_list or not user_can_manage_org_lists(user, org_list.organization):
        return None
    return org_list


def _remember_list_on_attachment(att: MessageAttachment, org_list: OrganizationList) -> None:
    metadata = dict(att.metadata) if isinstance(att.metadata, dict) else {}
    metadata[LIST_FROM_ATTACHMENT_ID_KEY] = str(org_list.id)
    metadata[LIST_FROM_ATTACHMENT_ORG_KEY] = str(org_list.organization_id)
    att.metadata = metadata
    att.save(update_fields=["metadata"])


def clear_attachment_list_links(list_id) -> None:
    rows = MessageAttachment.objects.filter(
        **{f"metadata__{LIST_FROM_ATTACHMENT_ID_KEY}": str(list_id)}
    )
    for att in rows.iterator():
        metadata = dict(att.metadata) if isinstance(att.metadata, dict) else {}
        metadata.pop(LIST_FROM_ATTACHMENT_ID_KEY, None)
        metadata.pop(LIST_FROM_ATTACHMENT_ORG_KEY, None)
        att.metadata = metadata
        att.save(update_fields=["metadata"])


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class OrganizationListCollectionView(View):
    def get(self, request, org_id: str):
        org = _get_org_or_403(request, org_id)
        if isinstance(org, JsonResponse):
            return org
        qs = OrganizationList.objects.filter(organization=org).order_by("-created_at")
        return JsonResponse({"lists": [_list_to_dict(row, include_config=False) for row in qs]})

    def post(self, request, org_id: str):
        org = _get_org_or_403(request, org_id)
        if isinstance(org, JsonResponse):
            return org
        name = request.POST.get("name", "").strip()
        description = request.POST.get("description", "").strip()
        uploaded = request.FILES.get("file")
        if not name:
            return JsonResponse({"error": "name is required"}, status=400)
        if not uploaded:
            return JsonResponse({"error": "file is required"}, status=400)
        org_list = OrganizationList(
            organization=org,
            name=name,
            description=description,
            uploaded_by=request.user,
        )
        try:
            _save_upload_file(org_list, uploaded)
            org_list.save()
            _enqueue_import(org_list)
        except Exception as exc:
            return error_response(exc)
        return JsonResponse({"list": _list_to_dict(org_list)}, status=202)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class OrganizationListDetailView(View):
    def get(self, request, org_id: str, list_id: str):
        org = _get_org_or_403(request, org_id)
        if isinstance(org, JsonResponse):
            return org
        org_list = _get_list_or_404(org, list_id)
        if isinstance(org_list, JsonResponse):
            return org_list
        return JsonResponse({"list": _list_to_dict(org_list)})

    def patch(self, request, org_id: str, list_id: str):
        org = _get_org_or_403(request, org_id)
        if isinstance(org, JsonResponse):
            return org
        org_list = _get_list_or_404(org, list_id)
        if isinstance(org_list, JsonResponse):
            return org_list
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON"}, status=400)
        if "name" in body:
            name = str(body.get("name") or "").strip()
            if name:
                org_list.name = name
        if "description" in body:
            org_list.description = str(body.get("description") or "")
        if "is_for_pld" in body or "pld_columns" in body:
            if body.get("is_for_pld") and not getattr(org, "pld_access_enabled", False):
                return JsonResponse(
                    {"error": "PLD is not enabled for this organization"},
                    status=400,
                )
            try:
                config = parse_list_config(org_list.config)
                if "is_for_pld" in body:
                    config.is_for_pld = bool(body.get("is_for_pld"))
                if "pld_columns" in body:
                    config.pld_columns = PldColumns.model_validate(
                        body.get("pld_columns") or {}
                    )
                org_list.config = parse_list_config(config.model_dump()).model_dump()
            except Exception as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            rebuild_pld_documents(org_list)
        org_list.save()
        return JsonResponse({"list": _list_to_dict(org_list)})

    def delete(self, request, org_id: str, list_id: str):
        org = _get_org_or_403(request, org_id)
        if isinstance(org, JsonResponse):
            return org
        org_list = _get_list_or_404(org, list_id)
        if isinstance(org_list, JsonResponse):
            return org_list
        if org_list.file:
            org_list.file.delete(save=False)
        list_id = org_list.id
        org_list.delete()
        clear_attachment_list_links(list_id)
        return JsonResponse({"ok": True})


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class OrganizationListFileView(View):
    def post(self, request, org_id: str, list_id: str):
        org = _get_org_or_403(request, org_id)
        if isinstance(org, JsonResponse):
            return org
        org_list = _get_list_or_404(org, list_id)
        if isinstance(org_list, JsonResponse):
            return org_list
        uploaded = request.FILES.get("file")
        if not uploaded:
            return JsonResponse({"error": "file is required"}, status=400)
        try:
            if org_list.file:
                org_list.file.delete(save=False)
            _save_upload_file(org_list, uploaded)
            org_list.save()
            _enqueue_import(org_list)
        except Exception as exc:
            return error_response(exc)
        org_list.refresh_from_db()
        return JsonResponse({"list": _list_to_dict(org_list)}, status=202)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class OrganizationListRecordsView(View):
    def get(self, request, org_id: str, list_id: str):
        org = _get_org_or_403(request, org_id)
        if isinstance(org, JsonResponse):
            return org
        org_list = _get_list_or_404(org, list_id)
        if isinstance(org_list, JsonResponse):
            return org_list
        try:
            page = max(1, int(request.GET.get("page", "1")))
        except ValueError:
            page = 1
        try:
            page_size = min(200, max(1, int(request.GET.get("page_size", "50"))))
        except ValueError:
            page_size = 50
        qs = OrganizationListRecord.objects.filter(organization_list=org_list).order_by(
            "position"
        )
        query = (request.GET.get("q") or "").strip()
        if query:
            from api.compliance.watchlists.search import search_terms

            for token in search_terms(query):
                qs = qs.filter(search_document__contains=token)
        total = qs.count()
        start = (page - 1) * page_size
        records = list(qs[start : start + page_size])
        return JsonResponse(
            {
                "page": page,
                "page_size": page_size,
                "total": total,
                "records": [_record_to_dict(r) for r in records],
            }
        )


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class OrganizationListPldSuggestionView(View):
    def post(self, request, org_id: str, list_id: str):
        org = _get_org_or_403(request, org_id)
        if isinstance(org, JsonResponse):
            return org
        if not getattr(org, "pld_access_enabled", False):
            return JsonResponse(
                {"error": "PLD is not enabled for this organization"},
                status=400,
            )
        org_list = _get_list_or_404(org, list_id)
        if isinstance(org_list, JsonResponse):
            return org_list
        suggestion = suggest_pld_columns(
            org_list,
            billing_user_id=getattr(org, "owner_id", None),
        )
        return JsonResponse(suggestion)


@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class OrganizationListFromAttachmentView(View):
    def post(self, request, org_id: str):
        org = _get_org_or_403(request, org_id)
        if isinstance(org, JsonResponse):
            return org
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON"}, status=400)
        if not isinstance(body, dict):
            return JsonResponse({"error": "Invalid JSON"}, status=400)

        try:
            attachment_id = uuid.UUID(str(body.get("attachment_id") or ""))
        except (ValueError, TypeError, AttributeError):
            return JsonResponse({"error": "attachment_id is required"}, status=400)

        try:
            att = MessageAttachment.objects.get(pk=attachment_id)
        except MessageAttachment.DoesNotExist:
            return JsonResponse({"error": "Attachment not found"}, status=404)
        if not user_can_access_attachment(att, user=request.user):
            return JsonResponse({"error": "Attachment not accessible"}, status=403)
        if att.kind != "file" or not att.file:
            return JsonResponse(
                {"error": "Only CSV and Excel files can be saved as a list."},
                status=400,
            )

        existing = _linked_list_for_attachment(att, request.user)
        if existing:
            payload = {"list": _list_to_dict(existing), "already_saved": True}
            return JsonResponse(payload, status=200)

        try:
            raw = _read_attachment_bytes(att)
        except Exception as exc:
            return error_response(exc)
        if not raw:
            return JsonResponse({"error": "The file is empty."}, status=400)

        display_name = attachment_display_name(att, "list.csv")
        content_type = att.content_type or ""
        try:
            fmt = detect_tabular_format(raw, display_name, content_type)
        except TabularParseError as exc:
            return JsonResponse({"error": str(exc)}, status=400)

        filename = _filename_with_format(display_name, fmt)
        requested = body.get("name")
        if isinstance(requested, str) and requested.strip():
            name = requested.strip()[:255]
        else:
            name = _list_name_from_filename(filename)
        if not name:
            return JsonResponse({"error": "name is required"}, status=400)

        uploaded = SimpleUploadedFile(filename, raw, content_type=content_type)
        org_list = OrganizationList(
            organization=org,
            name=name,
            description="",
            uploaded_by=request.user,
        )
        try:
            _save_upload_file(org_list, uploaded)
            org_list.save()
            _remember_list_on_attachment(att, org_list)
            _enqueue_import(org_list)
        except Exception as exc:
            return error_response(exc)
        return JsonResponse(
            {"list": _list_to_dict(org_list), "already_saved": False},
            status=202,
        )
