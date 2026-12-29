import asyncio
import base64
import json
import os
import re
import time
from array import array
from collections import deque

import httpx
from websockets.asyncio.client import connect

from ..logger import get_custom_logger
from . import prompts
from .backend import Backend

logger = get_custom_logger("live_session")

LIVE_URL = "wss://api.openai.com/v1/live/sessions"
CALL_URL = "https://api.openai.com/v1/live/sessions"
AUDIO_RATE = 16000
CALL_AUDIO_RATE = 24000
AUDIO_FRAMES = 1500
MAX_MESSAGE_BYTES = 8 * 1024 * 1024
CONNECT_TIMEOUT_SECONDS = 15
READY_TIMEOUT_SECONDS = 15
CLOSE_WAIT_SECONDS = 15
ACKNOWLEDGEMENT_DELAY_MS = 800
TICK_SECONDS = 0.2
IDLE_SECONDS = 120
TASK_WAIT_SECONDS = 900
ANSWER_START_SECONDS = 10
PERSON_QUIET_SECONDS = 1.0
ANSWER_PAUSE_SECONDS = 0.6
GOODBYE_SECONDS = 1.5
LINE_GAP_SECONDS = 3.0
LINE_CHARS = 8000
LOUD = 100
SPEAKERS = {
    "session.input_transcript.delta": "person",
    "session.output_transcript.delta": "agent",
}
OTHER = {"person": "agent", "agent": "person"}
GOODBYE = re.compile(
    r"(?:^|[\s,.;!¡])(adi[oó]s|chao|chau|hasta (luego|pronto|ma[nñ]ana)|nos vemos|eso es todo|"
    r"good ?bye|bye( ?bye)?|see you( later)?|that'?s all|i'?m done)[\s,.!]*$",
    re.IGNORECASE,
)
DONE_RESPONSES = {
    "response.completed",
    "response.failed",
    "response.cancelled",
    "response.incomplete",
}


def _loud(pcm: bytes) -> bool:
    return max(map(abs, array("h", pcm))) > LOUD


class LiveSession:
    def __init__(
        self,
        context: dict,
        backend: Backend,
        *,
        send_audio,
        send_event,
        offer: str | None = None,
        clock=time.monotonic,
    ):
        self.context = context
        self.user_id = context["user_id"]
        self.agents = {agent["slug"]: agent for agent in context["agents"]}
        self.backend = backend
        self.send_audio, self.send_event = send_audio, send_event
        self.clock = clock
        self.offer = offer
        self.output_rate = AUDIO_RATE if offer is None else CALL_AUDIO_RATE
        self.video_since: float | None = None
        self.video_seconds = 0.0
        self.audio = asyncio.Queue(maxsize=AUDIO_FRAMES)
        self.ready = asyncio.Event()
        self.close_requested = asyncio.Event()
        self.closed = asyncio.Event()
        self.upstream = None
        self.reason = "ended"
        self.opened_at = self.last_activity = self.play_until = clock()
        self.connected_at: float | None = None
        self.person_heard_at = float("-inf")
        self.pending: set[str] = set()
        self.calls: set[str] = set()
        self.running: dict[str, asyncio.Task] = {}
        self.tool_error: BaseException | None = None
        self.results_pending = False
        self.tasks: dict[int, dict] = {}
        self.task_id = 0
        self.conversations: dict[str, str] = {}
        self.active: dict[str, int] = {}
        self.busy: dict[str, int] = {}
        self.queued: dict[str, deque[int]] = {}
        self.finished: deque[dict] = deque()
        self.answers: deque[str] = deque()
        self.answer_state: str | None = None
        self.asked_at = float("-inf")
        self.goodbye_at: float | None = None
        self.lines: dict[str, dict] = {}
        self.line_id = 0
        self.final_usage: dict = {}
        self.tokens = {"input_tokens": 0, "output_tokens": 0}

    def session_config(self) -> dict:
        audio = {"output": {"voice": self.context["voice"]}}
        if self.offer is None:
            audio["format"] = {"type": "audio/pcm", "rate": AUDIO_RATE}
        return {
            "model": self.context["live_model"],
            "instructions": prompts.voice_instructions(self.context),
            "audio": audio,
            "store": False,
            "delegation": {
                "type": "responses",
                "responses": {
                    "model": self.context["delegate_model"],
                    "reasoning": {"effort": self.context["delegate_reasoning"]},
                    "instructions": prompts.delegate_instructions(self.context),
                    "tools": [
                        prompts.send_tool(self.context["agents"]),
                        prompts.END_TOOL,
                    ],
                    "tool_choice": "auto",
                    "parallel_tool_calls": True,
                },
                "acknowledgement_delay_ms": ACKNOWLEDGEMENT_DELAY_MS,
            },
        }

    def set_video(self, on: bool) -> None:
        now = self.clock()
        if self.video_since is not None:
            self.video_seconds += now - self.video_since
        self.video_since = now if on and self.offer is not None else None

    def feed(self, pcm: bytes) -> None:
        if not self.close_requested.is_set() and not self.audio.full():
            self.audio.put_nowait(pcm)

    def finish(self, reason: str) -> None:
        if not self.close_requested.is_set():
            self.reason = reason
            self.close_requested.set()

    def agent_finished(self, event: dict) -> None:
        if str(event.get("conversation_id")) in self.active and not event.get(
            "next_agent_slug"
        ):
            self.finished.append(event)

    async def send(self, message: dict) -> None:
        await self.upstream.send(json.dumps(message))

    async def ask(self, text: str) -> None:
        await self.send(
            {
                "type": "response.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": text}],
                },
            }
        )
        await self.send({"type": "response.create"})

    async def continue_after_tools(self) -> None:
        if (
            self.pending
            or self.running
            or not self.results_pending
            or self.close_requested.is_set()
        ):
            return
        self.results_pending = False
        await self.send({"type": "response.create"})

    async def play(self, pcm: bytes) -> None:
        if not pcm or self.close_requested.is_set():
            return
        if _loud(pcm):
            now = self.clock()
            self.play_until = max(now, self.play_until) + len(pcm) / (
                2 * self.output_rate
            )
            self.last_activity = now
        if self.offer is None:
            await self.send_audio(pcm)

    async def transcript(self, speaker: str, delta: str) -> None:
        if not delta:
            return
        now = self.clock()
        if speaker == "person":
            if now < self.play_until:
                self.play_until = now
                await self.send_event({"type": "interrupted"})
            self.person_heard_at = now
        line = self.lines.get(speaker)
        other = self.lines.get(OTHER[speaker])
        if (
            line is None
            or now - line["at"] > LINE_GAP_SECONDS
            or (other is not None and other["id"] > line["id"])
        ):
            self.line_id += 1
            line = self.lines[speaker] = {"id": self.line_id, "text": ""}
        line["text"] = (line["text"] + delta)[-LINE_CHARS:]
        line["at"] = self.last_activity = now
        if speaker == "person":
            self.goodbye_at = now if GOODBYE.search(line["text"]) else None
        await self.send_event(
            {
                "type": "line",
                "id": line["id"],
                "speaker": speaker,
                "text": line["text"].strip(),
            }
        )

    def answering(self) -> bool:
        return self.answer_state is not None and self.person_heard_at < self.asked_at

    async def task_event(self, task: dict) -> None:
        await self.send_event(
            {
                "type": "task",
                "id": task["id"],
                "agent_slug": task["agent"]["slug"],
                "agent_name": task["agent"]["name"],
                "text": task["text"],
                "conversation_id": task["conversation_id"],
                "status": task["status"],
            }
        )

    async def start_task(self, task: dict) -> dict:
        slug = task["agent"]["slug"]
        self.busy[slug] = task["id"]
        task["started_at"] = self.clock()
        try:
            if slug not in self.conversations:
                self.conversations[slug] = await self.backend.new_conversation(slug)
            task["conversation_id"] = self.conversations[slug]
            self.active[task["conversation_id"]] = task["id"]
            started = await self.backend.start_task(
                task["conversation_id"], slug, task["text"]
            )
        except Exception:
            logger.exception("[live] could not start the agent task")
            started = False
        if not started:
            del self.busy[slug]
            self.active.pop(task["conversation_id"], None)
            task["status"] = "failed"
            await self.task_event(task)
            return prompts.NOT_STARTED
        task["status"] = "started"
        await self.task_event(task)
        return prompts.STARTED

    async def send_to_agent(self, arguments: dict) -> dict:
        agent = self.agents.get(str(arguments.get("agent") or ""))
        text = str(arguments.get("task") or "").strip()
        if agent is None:
            return prompts.NO_AGENT
        if not text:
            return prompts.NO_TASK
        if self.answering():
            return prompts.NOT_A_REQUEST
        self.task_id += 1
        task = self.tasks[self.task_id] = {
            "id": self.task_id,
            "agent": agent,
            "text": text,
            "conversation_id": None,
            "status": "queued",
        }
        if agent["slug"] in self.busy:
            self.queued.setdefault(agent["slug"], deque()).append(task["id"])
            await self.task_event(task)
            return prompts.QUEUED
        return await self.start_task(task)

    def goodbye_said(self) -> bool:
        if self.goodbye_at is None:
            return False
        now = self.clock()
        return (
            now - self.goodbye_at >= GOODBYE_SECONDS
            and now >= self.play_until + ANSWER_PAUSE_SECONDS
        )

    async def run_tool(self, call_id: str, name: str, arguments: dict) -> None:
        logger.info(f"[live] tool call: {name}")
        if name == prompts.END_TOOL["name"]:
            self.goodbye_at = self.clock()
            return
        result = await self.send_to_agent(arguments)
        self.last_activity = self.clock()
        if self.close_requested.is_set():
            return
        self.running.pop(call_id, None)
        await self.send(
            {
                "type": "response.item.create",
                "item": {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": json.dumps(result, ensure_ascii=False),
                },
            }
        )
        self.results_pending = True
        await self.continue_after_tools()

    def tool_done(self, call_id: str, task: asyncio.Task) -> None:
        self.running.pop(call_id, None)
        if not task.cancelled() and task.exception() is not None:
            self.tool_error = task.exception()

    async def backend_event(self, item: dict) -> None:
        kind = item.get("type", "")
        if kind == "response.created":
            if not self.pending:
                await self.send_event({"type": "busy", "busy": True})
            self.pending.add(item["response"]["id"])
            if self.answer_state == "asked":
                self.answer_state = "speaking"
        elif kind in DONE_RESPONSES:
            response = item.get("response", {})
            usage = response.get("usage") or {}
            for count in self.tokens:
                self.tokens[count] += usage.get(count, 0)
            self.pending.discard(response.get("id"))
            if not self.pending:
                await self.send_event({"type": "busy", "busy": False})
                if self.answer_state == "speaking":
                    self.answer_state = None
            await self.continue_after_tools()
        elif kind == "response.output_item.done":
            output = item.get("item", {})
            if output.get("type") != "function_call" or output["call_id"] in self.calls:
                return
            call_id = output["call_id"]
            self.calls.add(call_id)
            task = asyncio.create_task(
                self.run_tool(
                    call_id,
                    output.get("name", ""),
                    json.loads(output.get("arguments") or "{}"),
                )
            )
            self.running[call_id] = task
            task.add_done_callback(lambda done: self.tool_done(call_id, done))

    async def started(self) -> None:
        if self.ready.is_set():
            return
        self.connected_at = self.last_activity = self.clock()
        self.ready.set()
        await self.send_event({"type": "ready", "sample_rate": AUDIO_RATE})

    async def handle(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "session.started":
            await self.started()
        elif kind in SPEAKERS:
            await self.transcript(SPEAKERS[kind], message.get("delta", ""))
        elif kind == "session.output_audio.delta":
            await self.play(base64.b64decode(message["delta"], validate=True))
        elif kind == "response.event" and not self.close_requested.is_set():
            await self.backend_event(message.get("event", {}))
        elif kind == "error" and not self.close_requested.is_set():
            error = message.get("error", {})
            raise RuntimeError(
                f"GPT Live error: {error.get('code')}: {error.get('message', 'request failed')}"
            )
        elif kind == "session.closed":
            self.final_usage = message.get("usage") or {}
            self.closed.set()

    async def settle_tasks(self) -> None:
        now = self.clock()
        for conversation_id, task_id in self.active.items():
            if now - self.tasks[task_id]["started_at"] >= TASK_WAIT_SECONDS:
                self.finished.append(
                    {"conversation_id": conversation_id, "status": "error"}
                )
        while self.finished:
            event = self.finished.popleft()
            task_id = self.active.pop(str(event.get("conversation_id")), None)
            if task_id is None:
                continue
            task = self.tasks[task_id]
            slug = task["agent"]["slug"]
            del self.busy[slug]
            task["status"], answer = prompts.task_result(task, event)
            self.answers.append(answer)
            self.last_activity = now
            await self.task_event(task)
            waiting = self.queued.get(slug)
            while waiting and slug not in self.busy:
                following = self.tasks[waiting.popleft()]
                result = await self.start_task(following)
                if "error" in result:
                    self.answers.append(prompts.failed(following))

    def quiet(self) -> bool:
        now = self.clock()
        return not (
            self.answer_state is not None
            or self.pending
            or self.running
            or self.results_pending
            or now - self.person_heard_at < PERSON_QUIET_SECONDS
            or now < self.play_until + ANSWER_PAUSE_SECONDS
        )

    async def deliver_answer(self) -> None:
        if (
            self.answer_state == "asked"
            and self.clock() - self.asked_at >= ANSWER_START_SECONDS
        ):
            self.answer_state = None
        if self.answers and self.quiet():
            self.answer_state, self.asked_at = "asked", self.clock()
            self.last_activity = self.asked_at
            self.lines.pop("agent", None)
            await self.ask(self.answers.popleft())

    def idle(self) -> bool:
        return not (
            self.busy
            or self.answers
            or self.clock() - self.last_activity < IDLE_SECONDS
        )

    async def transmit(self) -> None:
        await self.ready.wait()
        while True:
            pcm = await self.audio.get()
            if not self.close_requested.is_set():
                await self.send(
                    {
                        "type": "session.input_audio.append",
                        "audio": base64.b64encode(pcm).decode("ascii"),
                    }
                )

    async def receive(self) -> None:
        async for raw in self.upstream:
            await self.handle(json.loads(raw))
            if self.closed.is_set():
                return
        self.finish("upstream_closed")

    async def lifetime(self) -> None:
        await asyncio.wait_for(self.ready.wait(), READY_TIMEOUT_SECONDS)
        while not self.close_requested.is_set():
            if self.tool_error is not None:
                raise self.tool_error
            if self.clock() - self.opened_at >= self.context["max_seconds"]:
                self.finish("time_limit")
            elif self.goodbye_said():
                self.finish("goodbye")
            elif self.idle():
                self.finish("inactivity")
            else:
                await self.settle_tasks()
                await self.deliver_answer()
                await asyncio.sleep(TICK_SECONDS)
        await self.send({"type": "session.close"})
        await asyncio.wait_for(self.closed.wait(), CLOSE_WAIT_SECONDS)

    async def open_call(self) -> str:
        async with httpx.AsyncClient(timeout=CONNECT_TIMEOUT_SECONDS) as client:
            response = await client.post(
                CALL_URL,
                headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                json={
                    "session": self.session_config(),
                    "transport": {"type": "webrtc", "sdp": self.offer},
                },
            )
        if response.status_code != 201:
            raise RuntimeError(
                f"GPT Live refused the call: {response.status_code}: {response.text[:500]}"
            )
        call = response.json()
        await self.send_event({"type": "answer", "sdp": call["transport"]["sdp"]})
        return f"{CALL_URL.replace('https', 'wss', 1)}/{call['session']['id']}/attach"

    async def converse(self) -> None:
        self.upstream = await connect(
            LIVE_URL if self.offer is None else await self.open_call(),
            additional_headers={
                "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"
            },
            max_size=MAX_MESSAGE_BYTES,
            open_timeout=CONNECT_TIMEOUT_SECONDS,
            close_timeout=3,
        )
        loops = []
        try:
            if self.offer is None:
                await self.send({"type": "session.start", "session": self.session_config()})
                loops = [asyncio.create_task(self.transmit())]
            else:
                await self.started()
            loops += [
                asyncio.create_task(self.receive()),
                asyncio.create_task(self.lifetime()),
            ]
            await asyncio.wait(loops, return_when=asyncio.FIRST_COMPLETED)
        finally:
            self.close_requested.set()
            for task in [*loops, *self.running.values()]:
                task.cancel()
            results = await asyncio.gather(*loops, return_exceptions=True)
            await self.upstream.close()
        for result in results:
            if isinstance(result, Exception):
                raise result

    def usage(self) -> dict:
        seconds = self.final_usage.get("seconds")
        if seconds is None:
            seconds = self.clock() - self.connected_at
        return {
            "user_id": self.user_id,
            "video_seconds": round(min(self.video_seconds, seconds), 1),
            "live_model": self.context["live_model"],
            "seconds": round(seconds, 1),
            "delegate_model": self.context["delegate_model"],
            **self.tokens,
        }

    async def run(self) -> None:
        failed = False
        try:
            await self.converse()
        except Exception:
            logger.exception("[live] the live voice session failed")
            failed = True
        self.set_video(False)
        if self.connected_at is not None:
            try:
                await self.backend.report_usage(self.usage())
            except Exception:
                logger.exception(
                    f"[live] could not bill the live voice session: {self.usage()}"
                )
        await self.send_event({"type": "ended", "reason": self.reason, "failed": failed})
