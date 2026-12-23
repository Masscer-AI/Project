import base64
import hashlib
import hmac
import time

SIGNATURE_TOLERANCE_SECONDS = 5 * 60


def _secret_bytes(secret: str) -> bytes:
    raw = secret.strip()
    if raw.startswith("whsec_"):
        raw = raw[len("whsec_"):]
    return base64.b64decode(raw)


def verify_resend_webhook_signature(
    *,
    raw_body: bytes,
    message_id: str,
    timestamp: str,
    signature_header: str,
    secret: str,
    now: float | None = None,
) -> bool:
    if not (secret and message_id and timestamp and signature_header):
        return False
    try:
        sent_at = int(timestamp)
        key = _secret_bytes(secret)
    except ValueError:
        return False
    current = time.time() if now is None else now
    if abs(current - sent_at) > SIGNATURE_TOLERANCE_SECONDS:
        return False

    signed_content = f"{message_id}.{timestamp}.".encode("utf-8") + raw_body
    expected = base64.b64encode(
        hmac.new(key, signed_content, hashlib.sha256).digest()
    ).decode("ascii")

    for part in signature_header.split():
        version, _, value = part.partition(",")
        if version == "v1" and hmac.compare_digest(value, expected):
            return True
    return False
