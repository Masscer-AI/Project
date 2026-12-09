"""
Agent loop with pluggable providers (OpenAI today; Google/Gemini planned).

Use :meth:`AgentLoop.create` to obtain an implementation. For OpenAI, ``run()``
expects input items in the **OpenAI Responses API** shape (see OpenAI docs).

Usage:
    from api.ai_layers.agent_loop import AgentLoop, make_notifier

    loop = AgentLoop.create(
        provider="openai",
        tools=[...],
        instructions="You are a helpful assistant.",
        model="gpt-4o",
        output_schema=MyResponseModel,       # optional Pydantic model
        on_event=make_notifier(user_id=42),   # optional real-time callback
    )
    result = loop.run([{"role": "user", "content": "Hello, what can you do?"}])
    print(result.output)
"""

from __future__ import annotations

import json
import logging
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, TypedDict

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from api.privacy.gate import responses_create

logger = logging.getLogger(__name__)

AgentProvider = Literal["openai", "google"]

class CancelledError(Exception):
    """Raised when an agent loop is cancelled before completion."""
    pass

class AgentTool(TypedDict, total=False):
    """
    Tool definition for the agent loop.

    - name: unique tool name (used by OpenAI to reference it)
    - description: human-readable description shown to the model
    - parameters: either a Pydantic BaseModel *class* or a raw JSON Schema dict
    - function: the Python callable to invoke when the tool is called
    """

    name: str
    description: str
    parameters: Any
    function: Callable

class ToolCallRecord(TypedDict, total=False):
    """Record of a single tool execution for logging/inspection."""

    tool_name: str
    arguments: dict
    result: str
    duration: float
    iteration: int
    error: str | None

@dataclass
class AgentLoopResult:
    """
    Result returned by :meth:`BaseAgentLoop.run`.

    - output: parsed Pydantic model if output_schema was provided, else raw string
    - messages: full conversation history (for inspection/logging)
    - iterations: how many loop iterations ran
    - tool_calls: log of every tool execution that happened
    - usage: accumulated token usage across all iterations
    """

    output: BaseModel | str
    messages: list[dict]
    iterations: int
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    usage: dict = field(default_factory=lambda: {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    })

LOOP_START = "loop_start"
ITERATION_START = "iteration_start"
TOOL_CALL_START = "tool_call_start"
TOOL_CALL_END = "tool_call_end"
RESPONSE = "response"
ERROR = "error"

def _is_pydantic_class(obj: Any) -> bool:
    """Check if obj is a Pydantic BaseModel *class* (not instance)."""
    return isinstance(obj, type) and issubclass(obj, BaseModel)

def _add_additional_properties_false(schema_obj: dict) -> None:
    """
    Recursively add additionalProperties: false to all object schemas.
    Required for OpenAI strict mode.
    """
    if not isinstance(schema_obj, dict):
        return

    if schema_obj.get("type") == "object":
        schema_obj["additionalProperties"] = False
        if "properties" in schema_obj:
            schema_obj["required"] = list(schema_obj["properties"].keys())

    for key, value in schema_obj.items():
        if key == "properties" and isinstance(value, dict):
            for prop_schema in value.values():
                _add_additional_properties_false(prop_schema)
        elif key == "items" and isinstance(value, dict):
            _add_additional_properties_false(value)
        elif key == "$defs" and isinstance(value, dict):
            for def_schema in value.values():
                _add_additional_properties_false(def_schema)
        elif key == "anyOf" and isinstance(value, list):
            for item in value:
                _add_additional_properties_false(item)

def _to_dict(obj: Any) -> Any:
    """
    Safely convert an OpenAI SDK Pydantic model to a plain dict.

    This avoids the ``by_alias: NoneType cannot be converted to PyBool``
    error that occurs in certain pydantic/pydantic-core versions when
    the SDK re-serialises its own output objects.
    """
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    if hasattr(obj, "model_dump"):
        try:
            return obj.model_dump()
        except Exception:
            pass
    if hasattr(obj, "model_dump_json"):
        try:
            return json.loads(obj.model_dump_json())
        except Exception:
            pass
    return obj

def _serialize_tool_result(tool_result: Any) -> str:
    """Serialize a tool function's return value to a string for OpenAI."""
    if tool_result is None:
        return '{"result": null}'
    if isinstance(tool_result, str):
        return tool_result
    if isinstance(tool_result, BaseModel):
        return json.dumps(tool_result.model_dump(), default=str)
    if isinstance(tool_result, dict):
        return json.dumps(tool_result, default=str)
    return json.dumps({"result": str(tool_result)}, default=str)

def successful_handoff_user_message(record: ToolCallRecord) -> str | None:
    """
    If this tool record is a successful handoff_to_agent call, return the
    user-visible message that should become the agent's final output.
    """
    if record.get("tool_name") != "handoff_to_agent" or record.get("error"):
        return None
    try:
        payload = json.loads(record.get("result") or "{}")
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(payload, dict) or not payload.get("success"):
        return None
    args = record.get("arguments") or {}
    if not isinstance(args, dict):
        return None
    text = (
        args.get("message_for_user") or args.get("user_message") or ""
    ).strip()
    return text or None

def _extract_output_text(response) -> str:
    """Extract text content from an OpenAI Responses API response object."""
    output_text = getattr(response, "output_text", None)
    if isinstance(output_text, str) and output_text:
        return output_text.strip()

    chunks = []
    for item in getattr(response, "output", []) or []:
        if getattr(item, "type", "") == "message":
            for content in getattr(item, "content", []) or []:
                if getattr(content, "type", "") in ("output_text", "text"):
                    text = getattr(content, "text", "")
                    if text:
                        chunks.append(text)
    return "".join(chunks).strip()

def _extract_json_from_text(text: str) -> dict:
    """Parse JSON from text, handling markdown code fences."""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Empty response received for structured output")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        if "```" in raw:
            for part in raw.split("```"):
                candidate = part.replace("json", "", 1).strip()
                if not candidate:
                    continue
                try:
                    return json.loads(candidate)
                except json.JSONDecodeError:
                    continue
        raise

def make_notifier(user_id: int) -> Callable[[str, dict], None]:
    """
    Convenience factory: returns an on_event callback that pushes events
    to the frontend via Redis pub/sub -> streaming server -> Socket.IO.

    Usage:
        loop = AgentLoop.create(..., on_event=make_notifier(user_id=42))
    """
    def _on_event(event_type: str, event_data: dict) -> None:
        from api.notify.actions import notify_user
        notify_user(user_id, f"agent_{event_type}", event_data)

    return _on_event

class BaseAgentLoop(ABC):
    """Abstract agent loop; implementations call different model APIs."""

    @property
    @abstractmethod
    def provider(self) -> AgentProvider:
        ...

    @abstractmethod
    def run(self, inputs: list[Any]) -> AgentLoopResult:
        """Run the loop until a final model response or limit/cancellation."""
        ...

class AgentLoop:
    """
    Factory for concrete :class:`BaseAgentLoop` implementations.

    Use :meth:`create` with ``provider="openai"`` (default), or ``provider="google"``
    for Vertex Gemini when the agent's :class:`~api.ai_layers.models.LanguageModel`
    belongs to the Google provider. For OpenAI, :meth:`BaseAgentLoop.run` inputs
    should follow OpenAI Responses API item shapes; Gemini loops accept simple
    ``role`` / ``content`` turns from :func:`api.ai_layers.tasks._build_agent_loop_inputs`.
    """

    @staticmethod
    def create(
        *,
        provider: AgentProvider = "openai",
        tools: list[AgentTool],
        instructions: str,
        model: str = "gpt-4o",
        output_schema: type[BaseModel] | None = None,
        max_iterations: int = 50,
        on_event: Callable[[str, dict], None] | None = None,
        api_key: str | None = None,
        check_cancelled: Callable[[], bool] | None = None,
        repair_model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> BaseAgentLoop:
        """Return the implementation for *provider* (``openai`` or ``google``)."""
        if provider == "openai":
            return OpenAIAgentLoop(
                tools=tools,
                instructions=instructions,
                model=model,
                output_schema=output_schema,
                max_iterations=max_iterations,
                on_event=on_event,
                api_key=api_key,
                check_cancelled=check_cancelled,
                repair_model=repair_model,
                reasoning_effort=reasoning_effort,
            )
        if provider == "google":
            from api.ai_layers.vertex_gemini_agent_loop import VertexGeminiAgentLoop

            return VertexGeminiAgentLoop(
                tools=tools,
                instructions=instructions,
                model=model,
                output_schema=output_schema,
                max_iterations=max_iterations,
                on_event=on_event,
                check_cancelled=check_cancelled,
                reasoning_level=reasoning_effort,
            )
        raise ValueError(f"Unknown agent provider: {provider!r}")

class OpenAIAgentLoop(BaseAgentLoop):
    """
    Agent loop using OpenAI Responses API (function calling, optional structured output).
    """

    def __init__(
        self,
        tools: list[AgentTool],
        instructions: str,
        model: str = "gpt-4o",
        output_schema: type[BaseModel] | None = None,
        max_iterations: int = 50,
        on_event: Callable[[str, dict], None] | None = None,
        api_key: str | None = None,
        check_cancelled: Callable[[], bool] | None = None,
        repair_model: str | None = None,
        reasoning_effort: str | None = None,
    ):
        self.instructions = instructions
        self.model = model
        self.output_schema = output_schema
        self.max_iterations = max_iterations
        self.on_event = on_event
        self.check_cancelled = check_cancelled
        self.repair_model = repair_model or "gpt-4o-mini"
        self.reasoning_effort = reasoning_effort

        resolved_key = api_key or os.environ.get("OPENAI_API_KEY")
        max_retries = int(os.environ.get("OPENAI_MAX_RETRIES", "2"))
        self.client = OpenAI(
            api_key=resolved_key,
            max_retries=max_retries,
        )

        self.tool_definitions: list[dict] = []
        self.tool_functions: dict[str, Callable] = {}
        self.tool_param_models: dict[str, type[BaseModel] | None] = {}

        for tool in tools:
            self._register_tool(tool)

    @property
    def provider(self) -> AgentProvider:
        return "openai"

    def _register_tool(self, tool: AgentTool) -> None:
        """Process a single AgentTool and register it."""
        name = tool["name"]
        description = tool["description"]
        parameters = tool["parameters"]
        func = tool["function"]

        if _is_pydantic_class(parameters):
            schema = parameters.model_json_schema()
            self.tool_param_models[name] = parameters
        elif isinstance(parameters, dict):
            schema = dict(parameters)
            self.tool_param_models[name] = None
        else:
            raise TypeError(
                f"Tool '{name}' parameters must be a Pydantic BaseModel class "
                f"or a JSON Schema dict, got {type(parameters)}"
            )

        _add_additional_properties_false(schema)

        definition = {
            "type": "function",
            "name": name,
            "description": description,
            "parameters": schema,
            "strict": True,
        }

        self.tool_definitions.append(definition)
        self.tool_functions[name] = func

    def run(self, inputs: list[Any]) -> AgentLoopResult:
        """
        Run the agent loop.

        Args:
            inputs: ordered list of OpenAI Responses API input items, e.g.
                [{"role": "user", "content": "Hello"}]
                Include previous conversation turns here if you want the model
                to have full conversational context.

        Returns:
            AgentLoopResult with the final output, conversation history,
            iteration count, and tool call log.

        Raises:
            ValueError: if the agent fails to produce output within max_iterations
        """
        self._emit(LOOP_START, {"model": self.model, "max_iterations": self.max_iterations})

        if not inputs or not isinstance(inputs, list):
            raise ValueError("run(inputs=...) requires a non-empty list of input messages")

        messages: list[Any] = list(inputs)
        tool_call_log: list[ToolCallRecord] = []
        total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        iteration = 0

        while iteration < self.max_iterations:
            if self.check_cancelled and self.check_cancelled():
                logger.info("Iteration %d: Loop cancelled by check_cancelled", iteration)
                self._emit(ERROR, {"error": "Cancelled", "iteration": iteration})
                raise CancelledError("Agent loop was cancelled")

            iteration += 1
            self._emit(ITERATION_START, {"iteration": iteration})

            try:
                request = {
                    "model": self.model,
                    "instructions": self.instructions,
                    "input": messages,
                    "tools": self.tool_definitions if self.tool_definitions else None,
                    "tool_choice": "auto" if self.tool_definitions else None,
                }
                if self.reasoning_effort:
                    request["reasoning"] = {"effort": self.reasoning_effort}
                if self.output_schema is not None:
                    from api.utils.openai_functions import _response_text_format_from_pydantic

                    request["text"] = {
                        "format": _response_text_format_from_pydantic(self.output_schema)
                    }
                response = responses_create(self.client, **request)
            except Exception as e:
                self._emit(ERROR, {"error": str(e), "iteration": iteration})
                raise

            resp_usage = getattr(response, "usage", None)
            if resp_usage:
                total_usage["prompt_tokens"] += getattr(resp_usage, "input_tokens", 0) or 0
                total_usage["completion_tokens"] += getattr(resp_usage, "output_tokens", 0) or 0
                total_usage["total_tokens"] += (
                    (getattr(resp_usage, "input_tokens", 0) or 0)
                    + (getattr(resp_usage, "output_tokens", 0) or 0)
                )

            tool_calls_found = []
            message_outputs = []

            if hasattr(response, "output") and response.output:
                for output_item in response.output:
                    item_type = getattr(output_item, "type", None)
                    if item_type == "function_call":
                        tool_calls_found.append(output_item)
                    elif item_type == "message":
                        message_outputs.append(output_item)
                    messages.append(_to_dict(output_item))

            if tool_calls_found:
                logger.info(
                    "Iteration %d: %d tool call(s) requested",
                    iteration, len(tool_calls_found),
                )

                for tool_call in tool_calls_found:
                    if self.check_cancelled and self.check_cancelled():
                        logger.info("Iteration %d: Loop cancelled before executing tool %s", iteration, getattr(tool_call, "name", "unknown"))
                        self._emit(ERROR, {"error": "Cancelled", "iteration": iteration})
                        raise CancelledError("Agent loop was cancelled")

                    record = self._execute_tool_call(tool_call, iteration)
                    tool_call_log.append(record)

                    messages.append({
                        "type": "function_call_output",
                        "call_id": getattr(tool_call, "call_id", f"call_{record['tool_name']}"),
                        "output": record.get("result", ""),
                    })

                    handoff_text = successful_handoff_user_message(record)
                    if handoff_text is not None:
                        logger.info(
                            "Iteration %d: successful handoff_to_agent — ending loop",
                            iteration,
                        )
                        self._emit(RESPONSE, {
                            "output": handoff_text,
                            "iterations": iteration,
                            "handoff": True,
                        })
                        return AgentLoopResult(
                            output=handoff_text,
                            messages=messages,
                            iterations=iteration,
                            tool_calls=tool_call_log,
                            usage=total_usage,
                        )

                continue

            text = _extract_output_text(response)

            if text:
                output = self._parse_output(text)
                self._emit(RESPONSE, {
                    "output": str(output),
                    "iterations": iteration,
                })
                return AgentLoopResult(
                    output=output,
                    messages=messages,
                    iterations=iteration,
                    tool_calls=tool_call_log,
                    usage=total_usage,
                )

            logger.warning("Iteration %d: no tool calls and no text output", iteration)

        self._emit(ERROR, {"error": "Max iterations reached", "iterations": iteration})
        raise ValueError(
            f"Agent failed to produce a response after {self.max_iterations} iterations"
        )

    def _execute_tool_call(self, tool_call: Any, iteration: int) -> ToolCallRecord:
        """Execute a single tool call and return a record."""
        tool_name = getattr(tool_call, "name", "unknown")
        raw_arguments = getattr(tool_call, "arguments", "{}")

        if isinstance(raw_arguments, str):
            try:
                parsed_args = json.loads(raw_arguments)
            except json.JSONDecodeError:
                parsed_args = {}
        else:
            parsed_args = raw_arguments

        self._emit(TOOL_CALL_START, {
            "tool_name": tool_name,
            "arguments": parsed_args,
            "iteration": iteration,
        })

        record: ToolCallRecord = {
            "tool_name": tool_name,
            "arguments": parsed_args,
            "iteration": iteration,
            "error": None,
        }

        start = time.time()
        try:
            if tool_name not in self.tool_functions:
                raise ValueError(f"Unknown tool: {tool_name}")

            func = self.tool_functions[tool_name]

            param_model = self.tool_param_models.get(tool_name)
            if param_model is not None:
                validated = param_model(**parsed_args)
                tool_output = func(**validated.model_dump())
            else:
                tool_output = func(**parsed_args)

            result_str = _serialize_tool_result(tool_output)
            record["result"] = result_str

        except Exception as e:
            logger.error("Tool %s failed: %s", tool_name, str(e))
            result_str = json.dumps({"error": f"Tool execution failed: {str(e)}"})
            record["result"] = result_str
            record["error"] = str(e)

        duration = time.time() - start
        record["duration"] = duration

        self._emit(TOOL_CALL_END, {
            "tool_name": tool_name,
            "duration": duration,
            "result_length": len(result_str),
            "error": record.get("error"),
            "iteration": iteration,
        })

        logger.info(
            "Tool %s completed in %.2fs (result_length=%d)",
            tool_name, duration, len(result_str),
        )

        return record

    def _parse_output(self, text: str) -> BaseModel | str:
        """Parse the final text into output_schema if provided, else raw string."""
        if self.output_schema is None:
            return text

        try:
            json_data = _extract_json_from_text(text)
            return self.output_schema.model_validate(json_data)
        except (json.JSONDecodeError, ValueError, ValidationError) as e:
            logger.warning(
                "Direct JSON parse failed (%s). Final model response:\n%s",
                e,
                text,
            )

        try:
            from api.utils.openai_functions import _response_text_format_from_pydantic

            parse_response = responses_create(
                self.client,
                model=self.repair_model,
                instructions=(
                    "Parse the following response into the required JSON format. "
                    "Do not change the wording, simply extract and structure the information."
                ),
                input=text,
                text={"format": _response_text_format_from_pydantic(self.output_schema)},
            )
            parsed_text = _extract_output_text(parse_response)
            json_data = _extract_json_from_text(parsed_text)
            return self.output_schema.model_validate(json_data)
        except Exception as parse_error:
            logger.error("AI-assisted parse failed: %s", parse_error)
            logger.warning("Unparsed final model response:\n%s", text)
            return text

    def _emit(self, event_type: str, event_data: dict) -> None:
        """Emit an event via the on_event callback if one is registered."""
        if self.on_event is not None:
            try:
                self.on_event(event_type, event_data)
            except Exception as e:
                logger.warning("on_event callback failed for %s: %s", event_type, e)
