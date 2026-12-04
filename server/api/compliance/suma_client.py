"""HTTP client for the SUMA / VeriDocID government API."""

from __future__ import annotations

import time

import requests
from django.conf import settings


INE_TIMEOUT = 60


class SumaAPIError(Exception):
    def __init__(self, status_code: int, body: str):
        self.status_code = status_code
        self.body = body
        super().__init__(f"SUMA API error ({status_code}): {body}")


class SumaRetryableError(Exception):
    """Timeouts and connection errors that Celery should retry."""


class SumaClient:
    def __init__(
        self,
        *,
        client_id: str | None = None,
        client_secret: str | None = None,
        base_url: str | None = None,
        timeout: int = 30,
    ):
        self.client_id = client_id if client_id is not None else settings.SUMA_CLIENT_ID
        self.client_secret = (
            client_secret if client_secret is not None else settings.SUMA_CLIENT_SECRET
        )
        self.base_url = (base_url or settings.SUMA_BASE_URL).rstrip("/")
        self.timeout = timeout
        self._access_token = ""
        self._token_expires_at = 0.0
        if not self.client_id or not self.client_secret:
            raise SumaAPIError(
                0, "SUMA_CLIENT_ID / SUMA_CLIENT_SECRET are not configured on this server."
            )

    def login(self) -> str:
        response = self._request(
            "POST",
            f"{self.base_url}/auth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "audience": "veridocid",
            },
            timeout=self.timeout,
        )
        if not response.ok:
            raise SumaAPIError(response.status_code, response.text)
        payload = response.json() if response.content else {}
        token = str(payload.get("access_token") or payload.get("token") or "").strip()
        if not token:
            raise SumaAPIError(response.status_code, response.text)
        expires = payload.get("expires_in")
        try:
            lifetime = max(int(expires), 60)
        except (TypeError, ValueError):
            lifetime = 300
        self._access_token = token
        self._token_expires_at = time.time() + lifetime - 30
        return token

    def _token(self) -> str:
        if self._access_token and time.time() < self._token_expires_at:
            return self._access_token
        return self.login()

    def validate_curp(self, *, request_id: str, curp: str) -> dict:
        return self._post_json(
            "/gov/curp",
            {"id": request_id, "curp": curp},
        )

    def validate_ine(self, *, request_id: str, **fields: str) -> dict:
        body = {"id": request_id}
        for key, value in fields.items():
            text = str(value or "").strip()
            if text:
                body[key] = text
        return self._post_json("/gov/ine", body, timeout=INE_TIMEOUT)

    def _request(self, method: str, url: str, **kwargs):
        try:
            if method.upper() == "POST":
                return requests.post(url, **kwargs)
            return requests.request(method, url, **kwargs)
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise SumaRetryableError(str(exc)) from exc

    def _post_json(self, path: str, body: dict, timeout: int | None = None) -> dict:
        url = f"{self.base_url}{path}"
        wait = timeout if timeout is not None else self.timeout
        response = self._request(
            "POST",
            url,
            json=body,
            headers={"Authorization": f"Bearer {self._token()}"},
            timeout=wait,
        )
        if response.status_code == 401:
            self._access_token = ""
            response = self._request(
                "POST",
                url,
                json=body,
                headers={"Authorization": f"Bearer {self.login()}"},
                timeout=wait,
            )
        if response.status_code in {200, 201}:
            if not response.content:
                return {}
            payload = response.json()
            if isinstance(payload, dict):
                return payload
            raise SumaAPIError(response.status_code, response.text)
        if response.status_code == 400:
            payload = response.json() if response.content else {}
            if isinstance(payload, dict):
                error = payload.get("error")
                messages = []
                if isinstance(error, dict):
                    raw = error.get("message")
                    if isinstance(raw, list):
                        messages = [str(item) for item in raw]
                    elif raw:
                        messages = [str(raw)]
                joined = " ".join(messages).lower()
                if "curp" in joined and "format" in joined:
                    return {
                        "estatus": "Error",
                        "claveMensaje": "4",
                        "mensaje": " ".join(messages) or "CURP no valido",
                    }
                if path.rstrip("/").endswith("/gov/ine"):
                    clave = "4"
                    if "cic" in joined:
                        clave = "5"
                    elif "ocr" in joined:
                        clave = "6"
                    elif "elector" in joined:
                        clave = "7"
                    elif "emisi" in joined:
                        clave = "8"
                    return {
                        "estatus": "Error",
                        "claveMensaje": clave,
                        "mensaje": " ".join(messages) or "Error de datos",
                    }
        raise SumaAPIError(response.status_code, response.text)
