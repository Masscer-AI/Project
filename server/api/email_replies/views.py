import json
import logging

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .signature import verify_resend_webhook_signature
from .tasks import process_inbound_email_reply

logger = logging.getLogger(__name__)


@csrf_exempt
@require_POST
def resend_webhook(request):
    secret = getattr(settings, "RESEND_WEBHOOK_SECRET", "") or ""
    verified = verify_resend_webhook_signature(
        raw_body=request.body,
        message_id=request.headers.get("svix-id", ""),
        timestamp=request.headers.get("svix-timestamp", ""),
        signature_header=request.headers.get("svix-signature", ""),
        secret=secret,
    )
    if not verified:
        return HttpResponse(status=401)

    try:
        event = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponse(status=400)

    if event.get("type") != "email.received":
        return HttpResponse(status=200)

    email_id = (event.get("data") or {}).get("email_id")
    if not isinstance(email_id, str) or not email_id:
        return HttpResponse(status=400)

    process_inbound_email_reply.delay(email_id)
    return HttpResponse(status=200)
