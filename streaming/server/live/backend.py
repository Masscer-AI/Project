import os
from datetime import datetime, timezone

import httpx

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
DENIED = {401: "not_allowed", 402: "billing", 403: "not_allowed", 404: "not_found"}


class SessionDenied(Exception):
    def __init__(self, code: str, billing_reason: str | None):
        super().__init__(code)
        self.code = code
        self.billing_reason = billing_reason


class Backend:
    def __init__(self, token: str, timezone_name: str, locale: str):
        self.user_headers = {"Authorization": f"Token {token}"}
        self.timezone_name = timezone_name
        self.locale = locale

    async def open_session(self, conversation_id: str, agent_slug: str) -> dict:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{API_URL}/v1/ai_layers/live/session/",
                headers=self.user_headers,
                json={"conversation_id": conversation_id, "agent_slug": agent_slug},
            )
        if response.status_code in DENIED:
            raise SessionDenied(
                DENIED[response.status_code], response.json().get("billing_reason")
            )
        response.raise_for_status()
        return response.json()

    async def start_task(self, context: dict, task: str) -> bool:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{API_URL}/v1/ai_layers/agent-task/conversation/",
                headers=self.user_headers,
                json={
                    "conversation_id": context["conversation_id"],
                    "agent_slugs": [context["agent_slug"]],
                    "user_inputs": [{"type": "input_text", "text": task}],
                    "client_datetime": {
                        "utc_iso": datetime.now(timezone.utc).isoformat(),
                        "timezone": self.timezone_name,
                        "locale": self.locale,
                    },
                },
            )
        return response.status_code == 202 and "task_id" in response.json()

    async def save_messages(self, context: dict, messages: list[dict]) -> None:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{API_URL}/v1/ai_layers/live/messages/",
                headers=self.user_headers,
                json={
                    "conversation_id": context["conversation_id"],
                    "agent_slug": context["agent_slug"],
                    "messages": messages,
                },
            )
        response.raise_for_status()

    async def report_usage(self, usage: dict) -> None:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{API_URL}/v1/ai_layers/live/usage/",
                headers={
                    "Authorization": f"Bearer {os.environ['INTERNAL_MCP_INTROSPECT_TOKEN']}"
                },
                json=usage,
            )
        response.raise_for_status()
