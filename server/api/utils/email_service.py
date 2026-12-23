import os
from typing import Iterable, TypedDict

import requests


class EmailAttachment(TypedDict):
    filename: str
    content: str


class EmailService:
    """Simple Resend email client for backend usage."""

    BASE_URL = "https://api.resend.com/emails"
    RECEIVING_URL = "https://api.resend.com/emails/receiving"
    DEFAULT_FROM_EMAIL = "no-reply@mail.masscer.ai"

    def __init__(self, api_key: str | None = None, timeout_seconds: int = 20):
        self.api_key = api_key or os.environ.get("RESEND_API_KEY", "")
        self.timeout_seconds = timeout_seconds

        if not self.api_key:
            raise ValueError("RESEND_API_KEY is not configured")

    def send_email(
        self,
        to: str | Iterable[str],
        html: str,
        subject: str,
        from_email: str | None = None,
        from_name: str | None = None,
        attachments: list[EmailAttachment] | None = None,
        reply_to: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict:
        """
        Send an email with Resend.

        Args:
            to: recipient email or iterable of recipients.
            html: html body content.
            subject: email subject.
            from_email: sender email (defaults to no-reply@mail.masscer.ai).
            from_name: optional sender display name, e.g. "Masscer".
            attachments: optional list of {filename, content} with base64 content.
            reply_to: optional address replies should go to.
            headers: optional extra email headers, e.g. In-Reply-To.
        """
        recipients = [to] if isinstance(to, str) else list(to)
        if not recipients:
            raise ValueError("'to' must contain at least one recipient")
        if not html:
            raise ValueError("'html' cannot be empty")
        if not subject:
            raise ValueError("'subject' cannot be empty")

        sender_email = from_email or self.DEFAULT_FROM_EMAIL
        sender = f"{from_name} <{sender_email}>" if from_name else sender_email

        payload: dict = {
            "from": sender,
            "to": recipients,
            "subject": subject,
            "html": html,
        }
        if attachments:
            payload["attachments"] = attachments
        if reply_to:
            payload["reply_to"] = reply_to
        if headers:
            payload["headers"] = headers

        response = requests.post(
            self.BASE_URL,
            headers=self._auth_headers(),
            json=payload,
            timeout=self.timeout_seconds,
        )

        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            details = ""
            try:
                details = response.text
            except Exception:
                details = "<unable to read response body>"
            raise RuntimeError(f"Resend send_email failed: {details}") from exc

        return response.json()

    def get_received_email(self, email_id: str) -> dict:
        return self._get_json(f"{self.RECEIVING_URL}/{email_id}")

    def list_received_email_attachments(self, email_id: str) -> list[dict]:
        body = self._get_json(
            f"{self.RECEIVING_URL}/{email_id}/attachments", params={"limit": 100}
        )
        return list(body.get("data") or [])

    def _auth_headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _get_json(self, url: str, params: dict | None = None) -> dict:
        response = requests.get(
            url,
            headers=self._auth_headers(),
            params=params,
            timeout=self.timeout_seconds,
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"Resend GET {url} failed ({response.status_code}): {response.text[:500]}"
            )
        return response.json()
