import asyncio
import json
import os

import httpx
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from . import registry
from .backend import Backend, SessionDenied
from .session import LiveSession

router = APIRouter()

START_TIMEOUT_SECONDS = 10
OFFER_TIMEOUT_SECONDS = 30
MAX_OFFER_CHARS = 100_000
START_FIELDS = ("token", "timezone", "locale")


class Connection:
    def __init__(self, websocket: WebSocket):
        self.websocket = websocket
        self.open = True

    async def send_audio(self, pcm: bytes) -> None:
        if self.open:
            try:
                await self.websocket.send_bytes(pcm)
            except (WebSocketDisconnect, RuntimeError):
                self.open = False

    async def send_event(self, event: dict) -> None:
        if self.open:
            try:
                await self.websocket.send_json(event)
            except (WebSocketDisconnect, RuntimeError):
                self.open = False

    async def refuse(self, code: str, billing_reason: str | None = None) -> None:
        await self.send_event(
            {"type": "error", "code": code, "billing_reason": billing_reason}
        )
        await self.close()

    async def close(self) -> None:
        if self.open:
            self.open = False
            await self.websocket.close()

    async def start_message(self) -> dict | None:
        try:
            start = await asyncio.wait_for(
                self.websocket.receive_json(), START_TIMEOUT_SECONDS
            )
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError):
            return None
        if (
            isinstance(start, dict)
            and start.get("type") == "start"
            and all(isinstance(start.get(field), str) for field in START_FIELDS)
        ):
            return start
        return None

    async def offer(self) -> str | None:
        await self.send_event({"type": "offer_needed"})
        try:
            offer = await asyncio.wait_for(
                self.websocket.receive_json(), OFFER_TIMEOUT_SECONDS
            )
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError, KeyError):
            return None
        if not isinstance(offer, dict) or offer.get("type") != "offer":
            return None
        sdp = offer.get("sdp")
        if isinstance(sdp, str) and 0 < len(sdp) <= MAX_OFFER_CHARS:
            return sdp
        return None

    async def listen(self, session: LiveSession) -> None:
        while True:
            message = await self.websocket.receive()
            if message["type"] == "websocket.disconnect":
                self.open = False
                return
            if message.get("bytes") is not None:
                session.feed(message["bytes"])
                continue
            event = json.loads(message["text"])
            if event.get("type") == "end":
                session.finish("ended")
            elif event.get("type") == "video":
                session.set_video(event.get("on") is True)


def _configured() -> bool:
    return bool(
        os.getenv("OPENAI_API_KEY") and os.getenv("INTERNAL_MCP_INTROSPECT_TOKEN")
    )


@router.websocket("/live/ws")
async def live_voice(websocket: WebSocket):
    await websocket.accept()
    connection = Connection(websocket)
    start = await connection.start_message()
    if start is None:
        await connection.refuse("bad_request")
        return
    if not _configured():
        await connection.refuse("unavailable")
        return
    backend = Backend(start["token"], start["timezone"], start["locale"])
    try:
        context = await backend.open_session()
    except SessionDenied as denied:
        await connection.refuse(denied.code, denied.billing_reason)
        return
    except httpx.HTTPError:
        await connection.refuse("unavailable")
        return
    offer = None
    if context["video"]:
        offer = await connection.offer()
        if offer is None:
            await connection.refuse("bad_request")
            return
    session = LiveSession(
        context,
        backend,
        offer=offer,
        send_audio=connection.send_audio,
        send_event=connection.send_event,
    )
    registry.add(session)
    running = asyncio.create_task(session.run())
    listening = asyncio.create_task(connection.listen(session))
    try:
        await asyncio.wait([running, listening], return_when=asyncio.FIRST_COMPLETED)
    finally:
        session.finish("disconnected")
        listening.cancel()
        await asyncio.gather(running, listening, return_exceptions=True)
        registry.remove(session)
        await connection.close()
