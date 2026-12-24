from __future__ import annotations

from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from django.utils import timezone

from api.compliance.models import PLDClarificationRequest

MAX_REVIEW_MESSAGE = 400

_DECISION_LABELS = {
    "approved": "Aprobado",
    "info_requested": "Se solicitó más información",
}


def _reviewer(user) -> dict:
    name = (user.get_full_name() or "").strip() or user.username
    return {"id": user.id, "name": name, "email": user.email or ""}


def _decision_label(entry: dict) -> str:
    if entry.get("decision") == "approved" and entry.get("comment"):
        return "Aprobado con comentario"
    return _DECISION_LABELS.get(str(entry.get("decision") or ""), "")


def record_review(exp, user, decision: str, comment: str, request_id=None) -> dict:
    entry = {
        "decision": decision,
        "comment": comment,
        "reviewer": _reviewer(user),
        "at": timezone.now().isoformat(),
        "request_id": str(request_id) if request_id else None,
    }
    exp.screening_reviews = [*(exp.screening_reviews or []), entry]
    exp.save(update_fields=["screening_reviews", "updated_at"])
    return entry


def request_more_information(exp, user, message: str) -> PLDClarificationRequest:
    item = PLDClarificationRequest.objects.create(
        expedient=exp,
        stage=PLDClarificationRequest.Stage.SCREENING,
        prompt=message,
        answer_type=PLDClarificationRequest.AnswerType.EITHER,
    )
    record_review(exp, user, "info_requested", message, item.id)
    return item


def screening_requests(exp) -> list[dict]:
    if not exp:
        return []
    docs = {doc.slot_key: doc for doc in exp.documents.all()}
    rows = []
    for item in exp.clarification_requests.filter(
        stage=PLDClarificationRequest.Stage.SCREENING
    ).exclude(status=PLDClarificationRequest.Status.CANCELLED):
        doc = docs.get(item.slot_key)
        rows.append(
            {
                "id": str(item.id),
                "prompt": item.prompt,
                "status": item.status,
                "text_answer": item.text_answer,
                "document_filename": doc.original_filename if doc else "",
                "created_at": item.created_at.isoformat(),
                "answered_at": item.answered_at.isoformat() if item.answered_at else None,
            }
        )
    return rows


def email_information_request(
    *,
    to: str,
    organization_name: str,
    counterparty_name: str,
    message: str,
    expedient_url: str,
) -> None:
    from api.utils.email_service import EmailService

    org = escape(organization_name)
    url = escape(expedient_url, quote=True)
    body = "<br>".join(escape(line) for line in message.splitlines())
    html = f"""
        <div style="font-family: Arial, sans-serif; line-height: 1.5; color:#222;">
            <h2>Necesitamos más información para tu expediente</h2>
            <p>
                <strong>{org}</strong> revisó el expediente de
                <strong>{escape(counterparty_name)}</strong> y necesita lo siguiente:
            </p>
            <blockquote style="margin:12px 0;padding:12px 16px;border-left:4px solid #6e5bff;background:#f5f3ff;">
                {body}
            </blockquote>
            <p>
                Entra a tu expediente para responder. Puedes escribir la respuesta o
                subir el documento que te piden.
            </p>
            <p>
                <a href="{url}" style="display:inline-block;padding:10px 16px;background:#6e5bff;color:#fff;text-decoration:none;border-radius:6px;">
                    Abrir mi expediente
                </a>
            </p>
            <p>Si el botón no funciona, abre este enlace:</p>
            <p><a href="{url}">{url}</a></p>
        </div>
    """.strip()
    EmailService().send_email(
        to=to,
        subject=f"{organization_name} necesita más información para tu expediente",
        html=html,
        from_name="Masscer",
    )


def review_report_lines(exp) -> list[str]:
    lines = []
    for entry in (exp.screening_reviews or []) if exp else []:
        reviewer = entry.get("reviewer") or {}
        at = timezone.localtime(
            datetime.fromisoformat(entry["at"]), ZoneInfo("America/Mexico_City")
        ).strftime("%d/%m/%Y %H:%M (hora del centro de México)")
        who = reviewer.get("name") or ""
        if reviewer.get("email"):
            who = f"{who} <{reviewer['email']}>"
        lines.append(f"- {at} · {_decision_label(entry)} · {who}")
        if entry.get("comment"):
            label = (
                "Solicitud" if entry.get("decision") == "info_requested" else "Comentario"
            )
            lines.append(f"  {label}: {entry['comment']}")
    return lines
