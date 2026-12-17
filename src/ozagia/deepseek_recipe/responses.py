"""Protocol response chunk generators and response accumulators.

Implements Chat Completions, Anthropic Messages and OpenAI Responses streaming
shapes and their complete-response accumulators for the synchronous stream
processor.
"""
from __future__ import annotations

import copy
import hashlib
import json
import secrets
import string
import time
from typing import Any

from .stream import (
    FinishReason,
    OutputChunk,
    PromptUsage,
    TokenLogprob,
)


def _json_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _token_logprob_dict(logprob: TokenLogprob) -> dict[str, Any]:
    return {
        "token": logprob.token,
        "logprob": logprob.logprob,
        "bytes": list(logprob.bytes),
        "top_logprobs": [
            {"token": top.token, "logprob": top.logprob, "bytes": list(top.bytes)}
            for top in logprob.top_logprobs
        ],
    }


def _tool_call_id_checksum(text: str) -> int:
    # Upstream uses XXH3-64.  A stable digest with the same shape keeps IDs
    # deterministic in shape and checksummed; conversion only inspects the
    # ET_ marker position, not the hash algorithm.
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % 10000


def new_tool_call_id(index: int, empty_thinking: bool) -> str:
    alphabet = string.ascii_letters + string.digits
    random_part = "".join(secrets.choice(alphabet) for _ in range(20))
    mark = "ET_" if empty_thinking else ""
    body = f"call_{index:02}_{mark}{random_part}"
    checksum = _tool_call_id_checksum(body)
    return f"{body}{checksum:04}"


def is_empty_thinking_tool_call_id(value: str) -> bool:
    if not value.isascii():
        return False
    return ((len(value) > 10 and value[8:11] == "ET_")
            or (len(value) > 7 and value[6:8] == "ET"))


def _usage_chat(prompt: PromptUsage, completion: Any) -> dict[str, Any]:
    usage: dict[str, Any] = {
        "prompt_tokens": prompt.prompt_tokens,
        "completion_tokens": completion.completion_tokens,
        "total_tokens": prompt.prompt_tokens + completion.completion_tokens,
        "prompt_tokens_details": {"cached_tokens": prompt.prompt_cache_hit_tokens},
        "prompt_cache_hit_tokens": prompt.prompt_cache_hit_tokens,
        "prompt_cache_miss_tokens": max(
            0, prompt.prompt_tokens - prompt.prompt_cache_hit_tokens),
    }
    if completion.reasoning_tokens is not None:
        usage["completion_tokens_details"] = {
            "reasoning_tokens": completion.reasoning_tokens}
    return usage


# --------------------------------------------------------------------------- #
# Chat Completions
# --------------------------------------------------------------------------- #
class ChatCompletionChunkGenerator:
    _protocol_kind = "chat_completion"

    def __init__(self, response_id: str, model: str, include_usage: bool = True,
                 thinking_mode: bool = True) -> None:
        self.response_id = response_id
        self.model = model
        self.created = int(time.time())
        self.thinking_mode = thinking_mode
        self.starts_in_reasoning = thinking_mode
        self.include_usage = include_usage
        self.next_tool_call_index = 0
        self.reasoning_content = ""
        self.prompt_usage = PromptUsage()
        self.system_fingerprint: str | None = None

    def with_starts_in_reasoning(self, value: bool) -> "ChatCompletionChunkGenerator":
        self.starts_in_reasoning = value
        return self

    def _new_chunk(self, delta: dict[str, Any], logprobs: dict[str, Any] | None,
                   finish_reason: str | None,
                   usage: dict[str, Any] | None) -> list[Any]:
        chunk: dict[str, Any] = {
            "id": self.response_id,
            "object": "chat.completion.chunk",
            "created": self.created,
            "model": self.model,
            "system_fingerprint": self.system_fingerprint,
            "choices": [{
                "index": 0,
                "delta": delta,
                "logprobs": logprobs,
                "finish_reason": finish_reason,
            }],
        }
        if self.include_usage:
            chunk["usage"] = usage
        elif usage is not None:
            chunk["usage"] = usage
        return [ChatCompletionChunk(chunk)]

    def generate(self, chunk: OutputChunk) -> list[Any]:
        if chunk.kind == "start":
            self.prompt_usage = chunk.prompt_usage
            self.system_fingerprint = chunk.system_fingerprint
            delta: dict[str, Any] = {
                "role": "assistant",
                "content": None if self.starts_in_reasoning else "",
            }
            if self.starts_in_reasoning:
                delta["reasoning_content"] = ""
            elif self.thinking_mode:
                delta["reasoning_content"] = None
            return self._new_chunk(delta, None, None, None)
        if chunk.kind == "content":
            delta = {"content": chunk.content}
            if self.thinking_mode:
                delta["reasoning_content"] = None
            logprobs = None
            if chunk.logprobs is not None:
                logprobs = {"content": [_token_logprob_dict(lp) for lp in chunk.logprobs]}
            return self._new_chunk(delta, logprobs, None, None)
        if chunk.kind == "reasoning":
            self.reasoning_content += chunk.content
            delta = {"content": None, "reasoning_content": chunk.content}
            logprobs = None
            if chunk.logprobs is not None:
                logprobs = {
                    "reasoning_content": [_token_logprob_dict(lp) for lp in chunk.logprobs]}
            return self._new_chunk(delta, logprobs, None, None)
        if chunk.kind == "tool_call_begin":
            return []
        if chunk.kind == "tool_call_named":
            index = self.next_tool_call_index
            self.next_tool_call_index += 1
            empty_thinking = self.thinking_mode and not self.reasoning_content
            tool_call = {
                "index": index,
                "id": new_tool_call_id(index, empty_thinking),
                "type": "function",
                "function": {"name": chunk.tool_name, "arguments": ""},
            }
            return self._new_chunk({"tool_calls": [tool_call]}, None, None, None)
        if chunk.kind == "tool_call_arguments_delta":
            if self.next_tool_call_index == 0:
                return []
            index = self.next_tool_call_index - 1
            return self._new_chunk({
                "tool_calls": [{
                    "index": index,
                    "function": {"arguments": chunk.content},
                }]
            }, None, None, None)
        if chunk.kind == "finish":
            delta = {"content": "", "reasoning_content": None}
            if not self.thinking_mode:
                delta.pop("reasoning_content")
            usage = _usage_chat(chunk.prompt_usage, chunk.completion_usage)
            if not self.thinking_mode:
                usage.pop("completion_tokens_details", None)
            finish_reason = {
                FinishReason.Stop: "stop",
                FinishReason.StopSequence: "stop",
                FinishReason.EndOfStream: "stop",
                FinishReason.ToolCalls: "tool_calls",
                FinishReason.ContentFilter: "content_filter",
                FinishReason.Length: "length",
            }[chunk.finish_reason]
            return self._new_chunk(delta, None, finish_reason, usage)
        return []


class _ConsumedMixin:
    _consumed: bool

    def _require(self) -> Any:
        if self._consumed:
            raise RuntimeError("protocol chunk has been consumed")
        return self

    def _consume(self) -> Any:
        self._require()
        self._consumed = True
        return self


class ChatCompletionChunk(_ConsumedMixin):
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self._consumed = False

    def to_json(self) -> str:
        self._require()
        return _json_compact(self.data)


class ChatCompletionResponse:
    def __init__(self, id: str, model: str, created: int = 0,
                 prompt_tokens: int = 0, prompt_cache_hit_tokens: int = 0) -> None:
        self.id = id
        self.model = model
        self.created = int(created)
        self.prompt_tokens = int(prompt_tokens)
        self.prompt_cache_hit_tokens = int(prompt_cache_hit_tokens)
        self.choices: list[dict[str, Any]] = []
        self.usage: dict[str, Any] | None = None
        self.system_fingerprint: str | None = None

    @staticmethod
    def sse_event_name(chunk: ChatCompletionChunk) -> None:
        chunk._require()
        return None

    @staticmethod
    def sse_done_data() -> str | None:
        return "[DONE]"

    def accumulate(self, chunk: ChatCompletionChunk) -> None:
        data = chunk._consume().data
        usage = data.get("usage")
        if isinstance(usage, dict):
            self.usage = usage
        if self.system_fingerprint is None:
            self.system_fingerprint = data.get("system_fingerprint")
        for chunk_choice in data.get("choices", []):
            index = chunk_choice.get("index", 0)
            choice = next((c for c in self.choices if c["index"] == index), None)
            if choice is None:
                choice = {
                    "index": index,
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "reasoning_content": None,
                        "tool_calls": None,
                    },
                    "logprobs": None,
                    "finish_reason": None,
                }
                self.choices.append(choice)
            delta = chunk_choice.get("delta", {})
            message = choice["message"]
            if delta.get("role") is not None:
                message["role"] = delta["role"]
            if delta.get("content") is not None:
                message["content"] = (message["content"] or "") + delta["content"]
            if delta.get("reasoning_content") is not None:
                message["reasoning_content"] = (
                    message["reasoning_content"] or "") + delta["reasoning_content"]
            if delta.get("tool_calls"):
                if message["tool_calls"] is None:
                    message["tool_calls"] = []
                for tool_delta in delta["tool_calls"]:
                    if "id" in tool_delta:
                        call = dict(tool_delta)
                        call["function"] = dict(tool_delta["function"])
                        message["tool_calls"].append(call)
                    elif "function" in tool_delta:
                        index_tc = tool_delta.get("index")
                        target = next((call for call in message["tool_calls"]
                                       if call.get("index") == index_tc), None)
                        if target is not None:
                            target["function"]["arguments"] += tool_delta["function"].get(
                                "arguments", "")
            if chunk_choice.get("logprobs") is not None:
                if choice["logprobs"] is None:
                    choice["logprobs"] = {}
                for key in ("content", "reasoning_content"):
                    values = chunk_choice["logprobs"].get(key)
                    if values:
                        choice["logprobs"].setdefault(key, []).extend(values)
            if chunk_choice.get("finish_reason") is not None:
                choice["finish_reason"] = chunk_choice["finish_reason"]

    def to_json(self) -> str:
        body: dict[str, Any] = {
            "id": self.id,
            "object": "chat.completion",
            "created": self.created,
            "model": self.model,
            "choices": [],
            "system_fingerprint": self.system_fingerprint,
        }
        if self.usage is not None:
            body["usage"] = self.usage
        for choice in self.choices:
            message = {
                "role": choice["message"]["role"],
                "content": choice["message"]["content"],
            }
            if choice["message"]["reasoning_content"] is not None:
                message["reasoning_content"] = choice["message"]["reasoning_content"]
            if choice["message"]["tool_calls"] is not None:
                message["tool_calls"] = choice["message"]["tool_calls"]
            body["choices"].append({
                "index": choice["index"],
                "message": message,
                "logprobs": choice["logprobs"],
                "finish_reason": choice["finish_reason"],
            })
        return _json_compact(body)


# --------------------------------------------------------------------------- #
# Anthropic Messages
# --------------------------------------------------------------------------- #
class MessagesStreamEvent(_ConsumedMixin):
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self._consumed = False

    @property
    def event_type(self) -> str:
        return self.data["type"]

    def to_json(self) -> str:
        self._require()
        return _json_compact(self.data)


class MessagesChunkGenerator:
    _protocol_kind = "messages"

    def __init__(self, response_id: str, model: str,
                 thinking_mode: bool = True) -> None:
        self.response_id = response_id
        self.model = model
        self.thinking_mode = thinking_mode
        self.signature = response_id
        self.content_index = 0
        self.next_tool_call_index = 0
        self.reasoning_content = ""
        self.active: str | None = None
        self.prompt_usage = PromptUsage()
        self.started = False
        self.finished = False

    def with_signature(self, signature: str) -> "MessagesChunkGenerator":
        self.signature = signature
        return self

    def _close_block(self, events: list[Any]) -> None:
        if self.active is not None:
            if self.active == "thinking":
                events.append(MessagesStreamEvent({
                    "type": "content_block_delta",
                    "index": self.content_index,
                    "delta": {"type": "signature_delta", "signature": self.signature},
                }))
            events.append(MessagesStreamEvent({
                "type": "content_block_stop", "index": self.content_index}))
            self.content_index += 1
            self.active = None

    def _open_block(self, kind: str, content_block: dict[str, Any],
                    events: list[Any]) -> None:
        self._close_block(events)
        events.append(MessagesStreamEvent({
            "type": "content_block_start",
            "index": self.content_index,
            "content_block": content_block,
        }))
        if self.content_index == 0:
            events.append(MessagesStreamEvent({"type": "ping"}))
        self.active = kind

    def _delta(self, delta: dict[str, Any]) -> MessagesStreamEvent:
        return MessagesStreamEvent({
            "type": "content_block_delta",
            "index": self.content_index,
            "delta": delta,
        })

    def generate(self, chunk: OutputChunk) -> list[Any]:
        if self.finished:
            return []
        events: list[Any] = []
        if chunk.kind == "start":
            if self.started:
                return events
            self.started = True
            self.prompt_usage = chunk.prompt_usage
            events.append(MessagesStreamEvent({
                "type": "message_start",
                "message": MessagesResponse._blank(
                    self.response_id, self.model, chunk.prompt_usage),
            }))
            if self.thinking_mode:
                self._open_block(
                    "thinking",
                    {"type": "thinking", "thinking": "", "signature": ""}, events)
        elif chunk.kind == "content":
            if self.active != "text":
                self._open_block("text", {"type": "text", "text": ""}, events)
            events.append(self._delta({"type": "text_delta", "text": chunk.content}))
        elif chunk.kind == "reasoning":
            if self.active != "thinking":
                self._open_block(
                    "thinking",
                    {"type": "thinking", "thinking": "", "signature": ""}, events)
            self.reasoning_content += chunk.content
            events.append(self._delta({
                "type": "thinking_delta", "thinking": chunk.content}))
        elif chunk.kind == "tool_call_named":
            empty_thinking = self.thinking_mode and not self.reasoning_content
            call_id = new_tool_call_id(self.next_tool_call_index, empty_thinking)
            self.next_tool_call_index += 1
            self._open_block(
                "tool_use",
                {"type": "tool_use", "id": call_id, "name": chunk.tool_name, "input": {}},
                events)
        elif chunk.kind == "tool_call_arguments_delta":
            if self.active == "tool_use":
                events.append(self._delta({
                    "type": "input_json_delta", "partial_json": chunk.content}))
        elif chunk.kind == "finish":
            self._close_block(events)
            stop_reason = {
                FinishReason.Stop: "end_turn",
                FinishReason.EndOfStream: "end_turn",
                FinishReason.Length: "max_tokens",
                FinishReason.StopSequence: "stop_sequence",
                FinishReason.ToolCalls: "tool_use",
                FinishReason.ContentFilter: "refusal",
            }[chunk.finish_reason]
            events.append(MessagesStreamEvent({
                "type": "message_delta",
                "delta": {
                    "stop_reason": stop_reason,
                    "stop_sequence": chunk.stop_sequence,
                },
                "usage": _usage_messages(chunk.prompt_usage, chunk.completion_usage),
            }))
            events.append(MessagesStreamEvent({"type": "message_stop"}))
            self.finished = True
        return events


def _usage_messages(prompt: PromptUsage, completion: Any) -> dict[str, Any]:
    return {
        "input_tokens": max(0, prompt.prompt_tokens - prompt.prompt_cache_hit_tokens),
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": prompt.prompt_cache_hit_tokens,
        "output_tokens": completion.completion_tokens,
        "service_tier": "standard",
    }


class MessagesResponse:
    def __init__(self, id: str, model: str, created: int = 0,
                 prompt_tokens: int = 0, prompt_cache_hit_tokens: int = 0) -> None:
        self.id = id
        self.model = model
        self.created = int(created)
        self.role = "assistant"
        self.content: list[dict[str, Any]] = []
        self.stop_reason: str | None = None
        self.stop_sequence: str | None = None
        self.usage = _usage_messages(
            PromptUsage(prompt_tokens, prompt_cache_hit_tokens), _ZeroCompletion())
        self._partial_tool_inputs: dict[int, str] = {}

    @classmethod
    def _blank(cls, id: str, model: str, prompt: PromptUsage) -> dict[str, Any]:
        return {
            "id": id,
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": _usage_messages(prompt, _ZeroCompletion()),
        }

    @staticmethod
    def sse_event_name(event: MessagesStreamEvent) -> str:
        event._require()
        return event.event_type

    @staticmethod
    def sse_done_data() -> str | None:
        return None

    def accumulate(self, event: MessagesStreamEvent) -> None:
        data = event._consume().data
        kind = data.get("type")
        if kind == "message_start":
            message = data.get("message", {})
            self.id = message.get("id", self.id)
            self.model = message.get("model", self.model)
            self.role = message.get("role", "assistant")
            self.content = list(message.get("content", []))
            self.stop_reason = message.get("stop_reason")
            self.stop_sequence = message.get("stop_sequence")
            if isinstance(message.get("usage"), dict):
                self.usage = message["usage"]
        elif kind == "content_block_start":
            index = data.get("index")
            if index == len(self.content):
                self.content.append(data["content_block"])
        elif kind == "content_block_delta":
            index = data.get("index")
            if not isinstance(index, int) or index >= len(self.content):
                return
            block = self.content[index]
            delta = data.get("delta", {})
            if block.get("type") == "text" and delta.get("type") == "text_delta":
                block["text"] += delta.get("text", "")
            elif block.get("type") == "thinking" and delta.get("type") == "thinking_delta":
                block["thinking"] += delta.get("thinking", "")
            elif block.get("type") == "thinking" and delta.get("type") == "signature_delta":
                block["signature"] += delta.get("signature", "")
            elif block.get("type") == "tool_use" and delta.get("type") == "input_json_delta":
                self._partial_tool_inputs[index] = (
                    self._partial_tool_inputs.get(index, "") + delta.get("partial_json", ""))
        elif kind == "content_block_stop":
            index = data.get("index")
            if index in self._partial_tool_inputs:
                raw = self._partial_tool_inputs.pop(index)
                if 0 <= index < len(self.content) and self.content[index].get("type") == "tool_use":
                    try:
                        self.content[index]["input"] = json.loads(raw)
                    except (ValueError, TypeError):
                        self.content[index]["input"] = {}
        elif kind == "message_delta":
            delta = data.get("delta", {})
            self.stop_reason = delta.get("stop_reason")
            self.stop_sequence = delta.get("stop_sequence")
            if isinstance(data.get("usage"), dict):
                self.usage = data["usage"]

    def to_json(self) -> str:
        return _json_compact({
            "id": self.id,
            "type": "message",
            "role": self.role,
            "model": self.model,
            "content": self.content,
            "stop_reason": self.stop_reason,
            "stop_sequence": self.stop_sequence,
            "usage": self.usage,
        })


class _ZeroCompletion:
    completion_tokens = 0
    reasoning_tokens = None


# --------------------------------------------------------------------------- #
# OpenAI Responses
# --------------------------------------------------------------------------- #
class ResponsesStreamEvent(_ConsumedMixin):
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self._consumed = False

    @property
    def event_type(self) -> str:
        return self.data["type"]

    def to_json(self) -> str:
        self._require()
        return _json_compact(self.data)


class ResponsesEcho:
    def __init__(self, **values: Any) -> None:
        self._instructions = values.get("instructions")
        self._max_output_tokens = values.get("max_output_tokens")
        self._temperature = values.get("temperature", 1.0)
        self._top_p = values.get("top_p", 1.0)
        self._top_logprobs = values.get("top_logprobs", 0)
        self._user = values.get("user")
        self._reasoning = values.get("reasoning") or {
            "effort": None, "summary": None}
        self._text = values.get("text") or {
            "format": {"type": "text"}, "verbosity": None}
        self._tool_choice = values.get("tool_choice", "auto")
        self._tools = values.get("tools") or []

    @property
    def instructions(self) -> str | None:
        return self._instructions

    @property
    def max_output_tokens(self) -> int | None:
        return self._max_output_tokens

    @property
    def temperature(self) -> float:
        return self._temperature

    @property
    def top_p(self) -> float:
        return self._top_p

    @property
    def top_logprobs(self) -> int:
        return self._top_logprobs

    @property
    def user(self) -> str | None:
        return self._user

    def _fields(self) -> dict[str, Any]:
        return {
            "instructions": self._instructions,
            "max_output_tokens": self._max_output_tokens,
            "reasoning": self._reasoning,
            "temperature": self._temperature,
            "text": self._text,
            "tool_choice": self._tool_choice,
            "tools": self._tools,
            "top_logprobs": self._top_logprobs,
            "top_p": self._top_p,
            "user": self._user,
        }


def _usage_responses(prompt: PromptUsage, completion: Any) -> dict[str, Any]:
    return {
        "input_tokens": prompt.prompt_tokens,
        "input_tokens_details": {"cached_tokens": prompt.prompt_cache_hit_tokens},
        "output_tokens": completion.completion_tokens,
        "output_tokens_details": {
            "reasoning_tokens": completion.reasoning_tokens or 0},
        "total_tokens": prompt.prompt_tokens + completion.completion_tokens,
    }


class _CustomToolInputParser:
    """Decode the leading JSON ``input`` string of custom tool arguments."""

    _PREFIX_PARTS = ("{", '"input"', ":", '"')

    def __init__(self) -> None:
        self.state = "prefix"
        self.prefix = ""
        self.prefix_part = 0
        self.prefix_offset = 0
        self.escape = ""

    def feed(self, chunk: str) -> str:
        output: list[str] = []
        for ch in chunk:
            if self.state == "prefix":
                self._feed_prefix(ch, output)
            elif self.state == "value":
                self._feed_value(ch, output)
            elif self.state == "passthrough":
                output.append(ch)
            else:
                break
        return "".join(output)

    def finish(self) -> str:
        self.state = "done"
        result = self.prefix + self.escape
        self.prefix = ""
        self.escape = ""
        return result

    def _feed_prefix(self, ch: str, output: list[str]) -> None:
        self.prefix += ch
        part = self._PREFIX_PARTS[self.prefix_part]
        if ch == part[self.prefix_offset]:
            self.prefix_offset += 1
            if self.prefix_offset == len(part):
                self.prefix_part += 1
                self.prefix_offset = 0
                if self.prefix_part == len(self._PREFIX_PARTS):
                    self.prefix = ""
                    self.state = "value"
        elif self.prefix_offset != 0 or not ch.isspace():
            output.append(self.prefix)
            self.prefix = ""
            self.state = "passthrough"

    def _feed_value(self, ch: str, output: list[str]) -> None:
        if not self.escape:
            if ch == "\\":
                self.escape = ch
            elif ch == '"':
                self.state = "done"
            else:
                output.append(ch)
            return
        raw = self.escape + ch
        self.escape = ""
        if len(raw) == 2:
            if raw == "\\u":
                self.escape = raw
            else:
                self._decoded_escape(raw, output)
            return
        if not raw.startswith("\\u"):
            output.append(raw)
            return
        if len(raw) < 6:
            if self._partial_unicode(raw):
                self.escape = raw
            else:
                output.append(raw)
            return
        if len(raw) == 6:
            if not self._partial_unicode(raw):
                output.append(raw)
            elif self._surrogate(raw, 0xD800, 0xDBFF):
                self.escape = raw
            else:
                self._decoded_escape(raw, output)
            return
        if len(raw) < 12:
            if self._partial_unicode(raw[6:]):
                self.escape = raw
            else:
                output.append(raw)
            return
        if len(raw) == 12 and self._surrogate(raw[6:], 0xDC00, 0xDFFF):
            self._decoded_escape(raw, output)
        else:
            output.append(raw)

    @staticmethod
    def _decoded_escape(raw: str, output: list[str]) -> None:
        try:
            output.append(json.loads('"' + raw + '"'))
        except (ValueError, TypeError):
            output.append(raw)

    @staticmethod
    def _surrogate(raw: str, low: int, high: int) -> bool:
        try:
            value = int(raw[2:], 16)
        except (ValueError, IndexError):
            return False
        return low <= value <= high

    @staticmethod
    def _partial_unicode(raw: str) -> bool:
        return len(raw) <= 6 and (
            "\\u".startswith(raw)
            or (raw.startswith("\\u") and all(
                ch in "0123456789abcdefABCDEF" for ch in raw[2:])))


class ResponsesChunkGenerator:
    _protocol_kind = "responses"

    def __init__(self, response_id: str, model: str, thinking_mode: bool = True,
                 echo: ResponsesEcho | None = None,
                 namespace_tool_map: dict[str, tuple[str, str]] | None = None,
                 custom_tool_names: set[str] | None = None,
                 client_tool_search: bool = False) -> None:
        self.response_id = response_id
        self.model = model
        self.created_at = int(time.time())
        self.thinking_mode = thinking_mode
        self.reasoning_content = ""
        self.prompt_usage = PromptUsage()
        self.started = False
        self.finished = False
        self.sequence_number = 0
        self.next_tool_call_index = 0
        self.active: int | None = None
        self.active_kind: str | None = None
        self.namespace_tool_map = namespace_tool_map
        self.custom_tool_names = custom_tool_names or set()
        self.client_tool_search = client_tool_search
        self._custom_parsers: dict[int, _CustomToolInputParser] = {}
        fields = (echo or ResponsesEcho())._fields()
        self.fields = fields
        self.response: dict[str, Any] = {
            "id": response_id,
            "object": "response",
            "created_at": self.created_at,
            "status": "in_progress",
            "background": False,
            "completed_at": None,
            "content_filters": None,
            "error": None,
            "frequency_penalty": 0.0,
            "incomplete_details": None,
            "instructions": fields["instructions"],
            "max_output_tokens": fields["max_output_tokens"],
            "max_tool_calls": None,
            "model": model,
            "moderation": None,
            "output": [],
            "parallel_tool_calls": True,
            "presence_penalty": 0.0,
            "previous_response_id": None,
            "prompt_cache_key": None,
            "prompt_cache_retention": None,
            "reasoning": fields["reasoning"],
            "safety_identifier": None,
            "service_tier": "default",
            "store": False,
            "temperature": fields["temperature"],
            "text": fields["text"],
            "tool_choice": fields["tool_choice"],
            "tools": fields["tools"],
            "top_logprobs": fields["top_logprobs"],
            "top_p": fields["top_p"],
            "truncation": "disabled",
            "usage": None,
            "user": fields["user"],
            "metadata": {},
        }

    def with_namespace_tool_map(
            self, mapping: dict[str, tuple[str, str]]) -> "ResponsesChunkGenerator":
        self.namespace_tool_map = dict(mapping)
        return self

    def with_echo(self, echo: ResponsesEcho) -> "ResponsesChunkGenerator":
        self.fields = echo._fields()
        for key in ("instructions", "max_output_tokens", "reasoning",
                    "temperature", "text", "tool_choice", "tools",
                    "top_logprobs", "top_p", "user"):
            self.response[key] = self.fields[key]
        return self

    def _next(self) -> int:
        value = self.sequence_number
        self.sequence_number += 1
        return value

    def _emit(self, data: dict[str, Any], events: list[Any]) -> None:
        data = copy.deepcopy(data)
        data["sequence_number"] = self._next()
        events.append(ResponsesStreamEvent(data))

    def _close_item(self, status: str, events: list[Any]) -> None:
        if self.active is None:
            return
        index = self.active
        self.active = None
        item = self.response["output"][index]
        item["status"] = status
        kind = item["type"]
        if kind in ("message", "reasoning"):
            for content_index, part in enumerate(item.get("content", [])):
                item_id = item["id"]
                if part["type"] == "output_text":
                    self._emit({
                        "type": "response.output_text.done",
                        "item_id": item_id,
                        "output_index": index,
                        "content_index": content_index,
                        "text": part.get("text", ""),
                        "logprobs": part.get("logprobs", []),
                    }, events)
                elif part["type"] == "reasoning_text":
                    self._emit({
                        "type": "response.reasoning_text.done",
                        "item_id": item_id,
                        "output_index": index,
                        "content_index": content_index,
                        "text": part.get("text", ""),
                    }, events)
                self._emit({
                    "type": "response.content_part.done",
                    "item_id": item_id,
                    "output_index": index,
                    "content_index": content_index,
                    "part": part,
                }, events)
        elif kind == "function_call":
            self._emit({
                "type": "response.function_call_arguments.done",
                "item_id": item["id"],
                "output_index": index,
                "arguments": item.get("arguments", ""),
            }, events)
        elif kind == "custom_tool_call":
            self._emit({
                "type": "response.custom_tool_call_input.done",
                "item_id": item["id"],
                "output_index": index,
                "input": item.get("input", ""),
            }, events)
        self._emit({
            "type": "response.output_item.done",
            "item": item,
            "output_index": index,
        }, events)

    def _open_item(self, item: dict[str, Any], events: list[Any]) -> None:
        index = len(self.response["output"])
        self.response["output"].append(item)
        self.active = index
        self.active_kind = item["type"]
        emitted = copy.deepcopy(item)
        part = None
        if emitted["type"] in ("message", "reasoning") and emitted.get("content"):
            part = emitted["content"].pop()
        self._emit({
            "type": "response.output_item.added",
            "item": emitted,
            "output_index": index,
        }, events)
        if part is not None:
            self._emit({
                "type": "response.content_part.added",
                "item_id": item["id"],
                "output_index": index,
                "content_index": 0,
                "part": part,
            }, events)

    def _append_text(self, delta: str, logprobs: Any, reasoning: bool,
                     events: list[Any]) -> None:
        wants = "reasoning" if reasoning else "message"
        if self.active is None or self.active_kind != wants:
            self._close_item("completed", events)
            index = len(self.response["output"])
            if reasoning:
                item = {
                    "type": "reasoning",
                    "id": f"rs_{self.response_id}_{index}",
                    "status": "in_progress",
                    "content": [{"type": "reasoning_text", "text": ""}],
                    "summary": [],
                    "encrypted_content": f"{self.response_id}-0",
                }
            else:
                item = {
                    "type": "message",
                    "id": f"msg_{self.response_id}_{index}",
                    "status": "in_progress",
                    "role": "assistant",
                    "phase": "final_answer",
                    "content": [{
                        "type": "output_text",
                        "text": "",
                        "annotations": [],
                        "logprobs": [],
                    }],
                }
            self._open_item(item, events)
        index = self.active
        item = self.response["output"][index]
        part = item["content"][0]
        delta_logprobs = []
        if not reasoning and logprobs:
            delta_logprobs = [_token_logprob_dict(lp) for lp in logprobs]
        if reasoning:
            part["text"] += delta
            self._emit({
                "type": "response.reasoning_text.delta",
                "item_id": item["id"],
                "output_index": index,
                "content_index": 0,
                "delta": delta,
            }, events)
        else:
            part["text"] += delta
            part.setdefault("logprobs", []).extend(delta_logprobs)
            self._emit({
                "type": "response.output_text.delta",
                "item_id": item["id"],
                "output_index": index,
                "content_index": 0,
                "delta": delta,
                "logprobs": delta_logprobs,
            }, events)

    def _resolve_namespace(self, name: str) -> tuple[str, str | None]:
        if self.namespace_tool_map is not None:
            mapped = self.namespace_tool_map.get(name)
            if mapped:
                return mapped[1], mapped[0]
            return name, None
        if "::" in name:
            namespace, local = name.split("::", 1)
            return local, namespace
        return name, None

    def generate(self, chunk: OutputChunk) -> list[Any]:
        if self.finished or (not self.started and chunk.kind != "start"):
            return []
        events: list[Any] = []
        if chunk.kind == "start":
            if self.started:
                return events
            self.started = True
            self.prompt_usage = chunk.prompt_usage
            self._emit({"type": "response.created", "response": self.response}, events)
            self._emit({"type": "response.in_progress", "response": self.response}, events)
        elif chunk.kind == "content":
            self._append_text(chunk.content, chunk.logprobs, False, events)
        elif chunk.kind == "reasoning":
            self.reasoning_content += chunk.content
            self._append_text(chunk.content, None, True, events)
        elif chunk.kind == "tool_call_named":
            if self.active is not None and self.active_kind == "message":
                self.response["output"][self.active]["phase"] = "commentary"
            self._close_item("completed", events)
            index = len(self.response["output"])
            empty_thinking = self.thinking_mode and not self.reasoning_content
            call_id = new_tool_call_id(self.next_tool_call_index, empty_thinking)
            self.next_tool_call_index += 1
            if chunk.tool_name in self.custom_tool_names:
                item = {
                    "type": "custom_tool_call",
                    "id": f"ctc_{self.response_id}_{index}",
                    "status": "in_progress",
                    "call_id": call_id,
                    "name": chunk.tool_name,
                    "input": "",
                }
            else:
                name, namespace = self._resolve_namespace(chunk.tool_name)
                item = {
                    "type": "function_call",
                    "id": f"fc_{self.response_id}_{index}",
                    "status": "in_progress",
                    "call_id": call_id,
                    "name": name,
                    "arguments": "",
                }
                if namespace is not None:
                    item["namespace"] = namespace
            self._open_item(item, events)
            if item["type"] == "custom_tool_call":
                self._custom_parsers[index] = _CustomToolInputParser()
        elif chunk.kind == "tool_call_arguments_delta":
            if self.active is not None and self.active_kind == "function_call":
                item = self.response["output"][self.active]
                item["arguments"] += chunk.content
                self._emit({
                    "type": "response.function_call_arguments.delta",
                    "item_id": item["id"],
                    "output_index": self.active,
                    "delta": chunk.content,
                }, events)
            elif self.active is not None and self.active_kind == "custom_tool_call":
                item = self.response["output"][self.active]
                parser = self._custom_parsers.get(self.active)
                delta = parser.feed(chunk.content) if parser else chunk.content
                if delta:
                    item["input"] += delta
                    self._emit({
                        "type": "response.custom_tool_call_input.delta",
                        "item_id": item["id"],
                        "output_index": self.active,
                        "delta": delta,
                    }, events)
        elif chunk.kind == "finish":
            incomplete = chunk.finish_reason in (FinishReason.Length, FinishReason.ContentFilter)
            if chunk.finish_reason is FinishReason.Length:
                self.response["incomplete_details"] = {"reason": "max_output_tokens"}
            elif chunk.finish_reason is FinishReason.ContentFilter:
                self.response["incomplete_details"] = {"reason": "content_filter"}
            status = "incomplete" if incomplete else "completed"
            self.response["status"] = status
            self.response["usage"] = _usage_responses(
                chunk.prompt_usage, chunk.completion_usage)
            self.response["completed_at"] = int(time.time())
            self._close_item(status, events)
            self._emit({
                "type": ("response.incomplete" if incomplete
                         else "response.completed"),
                "response": self.response,
            }, events)
            self.finished = True
        return events


class ResponsesResponse:
    def __init__(self, id: str, model: str, created: int = 0,
                 prompt_tokens: int = 0, prompt_cache_hit_tokens: int = 0) -> None:
        del prompt_tokens, prompt_cache_hit_tokens
        self._data: dict[str, Any] = {
            "id": id,
            "object": "response",
            "created_at": int(created),
            "status": "in_progress",
            "background": False,
            "completed_at": None,
            "content_filters": None,
            "error": None,
            "frequency_penalty": 0.0,
            "incomplete_details": None,
            "instructions": None,
            "max_output_tokens": None,
            "max_tool_calls": None,
            "model": model,
            "moderation": None,
            "output": [],
            "parallel_tool_calls": True,
            "presence_penalty": 0.0,
            "previous_response_id": None,
            "prompt_cache_key": None,
            "prompt_cache_retention": None,
            "reasoning": {"effort": None, "summary": None},
            "safety_identifier": None,
            "service_tier": "default",
            "store": False,
            "temperature": 1.0,
            "text": {"format": {"type": "text"}, "verbosity": None},
            "tool_choice": "auto",
            "tools": [],
            "top_logprobs": 0,
            "top_p": 1.0,
            "truncation": "disabled",
            "usage": None,
            "user": None,
            "metadata": {},
        }

    @staticmethod
    def sse_event_name(event: ResponsesStreamEvent) -> str:
        event._require()
        return event.event_type

    @staticmethod
    def sse_done_data() -> str | None:
        return None

    def _item_index(self, item_id: str, output_index: int) -> int | None:
        output = self._data.get("output", [])
        if 0 <= output_index < len(output) and output[output_index].get("id") == item_id:
            return output_index
        return None

    def accumulate(self, event: ResponsesStreamEvent) -> None:
        data = event._consume().data
        kind = data.get("type")
        if kind in ("response.created", "response.in_progress",
                    "response.completed", "response.incomplete"):
            self._data = data["response"]
        elif kind == "response.output_item.added":
            index = data.get("output_index")
            if index == len(self._data["output"]):
                self._data["output"].append(data["item"])
        elif kind == "response.output_item.done":
            index = data.get("output_index")
            if 0 <= index < len(self._data["output"]):
                current = self._data["output"][index]
                if current.get("id") == data["item"].get("id"):
                    self._data["output"][index] = data["item"]
        elif kind == "response.content_part.added":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None:
                item = self._data["output"][index]
                content = item.setdefault("content", [])
                if data.get("content_index") == len(content):
                    content.append(data["part"])
        elif kind == "response.content_part.done":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None:
                item = self._data["output"][index]
                content_index = data.get("content_index", -1)
                if 0 <= content_index < len(item.get("content", [])):
                    item["content"][content_index] = data["part"]
        elif kind == "response.output_text.delta":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None:
                item = self._data["output"][index]
                content_index = data.get("content_index", 0)
                if 0 <= content_index < len(item.get("content", [])):
                    part = item["content"][content_index]
                    if part.get("type") == "output_text":
                        part["text"] += data.get("delta", "")
                        part.setdefault("logprobs", []).extend(data.get("logprobs", []))
        elif kind == "response.output_text.done":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None:
                item = self._data["output"][index]
                content_index = data.get("content_index", 0)
                if 0 <= content_index < len(item.get("content", [])):
                    part = item["content"][content_index]
                    part["text"] = data.get("text", "")
                    part["logprobs"] = data.get("logprobs", [])
        elif kind == "response.reasoning_text.delta":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None:
                item = self._data["output"][index]
                part = item["content"][data.get("content_index", 0)]
                if part.get("type") == "reasoning_text":
                    part["text"] += data.get("delta", "")
        elif kind == "response.reasoning_text.done":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None:
                item = self._data["output"][index]
                part = item["content"][data.get("content_index", 0)]
                if part.get("type") == "reasoning_text":
                    part["text"] = data.get("text", "")
        elif kind == "response.function_call_arguments.delta":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None and self._data["output"][index].get("type") == "function_call":
                self._data["output"][index]["arguments"] += data.get("delta", "")
        elif kind == "response.function_call_arguments.done":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None and self._data["output"][index].get("type") == "function_call":
                self._data["output"][index]["arguments"] = data.get("arguments", "")
        elif kind == "response.custom_tool_call_input.delta":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None and self._data["output"][index].get("type") == "custom_tool_call":
                self._data["output"][index]["input"] += data.get("delta", "")
        elif kind == "response.custom_tool_call_input.done":
            index = self._item_index(data.get("item_id", ""), data.get("output_index", -1))
            if index is not None and self._data["output"][index].get("type") == "custom_tool_call":
                self._data["output"][index]["input"] = data.get("input", "")

    def to_json(self) -> str:
        return _json_compact(self._data)


__all__ = [
    "ChatCompletionChunk", "ChatCompletionChunkGenerator", "ChatCompletionResponse",
    "MessagesChunkGenerator", "MessagesResponse", "MessagesStreamEvent",
    "ResponsesChunkGenerator", "ResponsesEcho", "ResponsesResponse",
    "ResponsesStreamEvent", "is_empty_thinking_tool_call_id", "new_tool_call_id",
]
