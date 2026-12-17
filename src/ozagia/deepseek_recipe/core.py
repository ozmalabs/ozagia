"""Core conversation, message, tool and image types.

The classes mirror the public Python bindings of ``deepseek-recipe-core`` and
the protocol-independent parts of ``deepseek-recipe``.  The module is pure
standard library and performs no I/O.
"""
from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Mapping

from .tokens import SpecialToken, SpecialTokens

MAX_JSON_DEPTH = 128
MAX_IMAGE_URL_LEN = 8192
IMAGE_SPECIAL_TOKEN_ID = 129264
UNSUPPORTED_IMAGE_ERROR_MESSAGE = (
    "You have uploaded an unsupported image. Please make sure your image is "
    "valid and has one of the following formats: webp, png, jpeg, and gif."
)
UNSUPPORTED_IMAGE_PLACEHOLDER = "[Unsupported Image]"
UNSUPPORTED_DOCUMENT_PLACEHOLDER = "[Unsupported Document]"
UNSUPPORTED_FILE_ERROR_MESSAGE = (
    "You have uploaded an unsupported file. Please make sure your file is valid "
    "and has one of the following formats: webp, png, jpeg, and gif."
)


# --------------------------------------------------------------------------- #
# JSON compatibility helpers
# --------------------------------------------------------------------------- #
def _check_json_number(value: int | float) -> int | float:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if not (-(1 << 63) <= value <= (1 << 64) - 1):
            raise OverflowError("integer is outside the JSON number range")
        return value
    if not math.isfinite(value):
        raise ValueError(f"{value} is not a finite JSON number")
    return value


def to_json_value(value: Any, _parents: list[int] | None = None) -> Any:
    """Convert a Python value to a fresh JSON-compatible value.

    Accepts ``None``, ``bool``, ``int``, ``float``, ``str``, ``list``,
    ``tuple`` and ``dict`` with string keys.  Circular references raise
    ``ValueError`` and more than 128 nested containers raise
    ``RecursionError``.
    """
    parents = _parents if _parents is not None else []
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return _check_json_number(value)
    if isinstance(value, float):
        return _check_json_number(value)
    pointer = id(value)
    if pointer in parents:
        raise ValueError("circular reference in JSON input")
    if len(parents) >= MAX_JSON_DEPTH:
        raise RecursionError(
            f"JSON input exceeds the maximum nesting depth of {MAX_JSON_DEPTH}")
    if isinstance(value, (list, tuple)):
        parents.append(pointer)
        try:
            return [to_json_value(item, parents) for item in value]
        finally:
            parents.pop()
    if isinstance(value, dict):
        parents.append(pointer)
        try:
            result: dict[str, Any] = {}
            for key, item in value.items():
                if not isinstance(key, str):
                    raise TypeError("JSON object keys must be str")
                result[key] = to_json_value(item, parents)
            return result
        finally:
            parents.pop()
    raise TypeError(f"{type(value).__name__} is not a JSON value")


def _json_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def stringify_spaced(value: Any) -> str:
    """Serialize JSON with Python spaced separators (serde_json values)."""
    # ``to_json_value`` gives us a safe copy; json.dumps uses ", " and ": ".
    return json.dumps(to_json_value(value), ensure_ascii=False, allow_nan=False)


def stringify_python_style(value: Any) -> str:
    """Serialize JSON with Python-style separators and float exponents."""
    return json.dumps(to_json_value(value), ensure_ascii=False, allow_nan=False)


def _obj(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be a JSON object")
    return value


# --------------------------------------------------------------------------- #
# Errors and options
# --------------------------------------------------------------------------- #
class ConversionError(Exception):
    """Raised when a protocol request is invalid or cannot be converted."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code
        error_type = "internal_error" if status_code >= 500 else "invalid_request_error"
        self.body = _json_compact({
            "error": {
                "message": message,
                "type": error_type,
                "param": None,
                "code": error_type,
            }
        })

    @classmethod
    def internal(cls, message: str) -> "ConversionError":
        return cls(message, status_code=500)


class ImageError(Exception):
    """An image source could not be fetched, decoded or preprocessed."""

    def __init__(self, message: str, *, kind: str = "Other",
                 retryable: bool = False) -> None:
        super().__init__(message)
        self.kind = kind
        self.is_retryable = retryable


class CalcResizeError(Exception):
    """An image could not be fitted into the model's token budget."""


class WebSearchBehavior(Enum):
    Drop = "drop"
    Reject = "reject"


class ReasoningContentBehavior(Enum):
    FillEmpty = "fill_empty"
    Reject = "reject"


class ModelVersion(Enum):
    """The model version a converted conversation targets."""

    DeepseekV4Pro = "DeepSeek-V4-Pro"
    DeepseekV41Flash = "DeepSeek-V4.1-Flash"

    def supports_image(self) -> bool:
        return self is ModelVersion.DeepseekV41Flash

    def supports_mid_conversation_system(self) -> bool:
        return self is ModelVersion.DeepseekV41Flash

    def resolve_top_p(self, top_p: float | None, thinking_mode: bool,
                      has_tools: bool) -> float:
        if self is ModelVersion.DeepseekV41Flash and thinking_mode:
            return max(1.0 if top_p is None else top_p, 0.95)
        if self is ModelVersion.DeepseekV4Pro and thinking_mode and has_tools:
            return 0.95
        if thinking_mode:
            return 1.0
        if self is ModelVersion.DeepseekV41Flash:
            return 1.0
        return 1.0 if top_p is None else top_p


class ConversionOptions:
    """Settings that control conversion of protocol requests."""

    DEFAULT_MAX_TOKENS_UPPER_BOUND = 393_216

    def __init__(
        self,
        *,
        default_thinking_mode: bool = True,
        reasoning_content_behavior: ReasoningContentBehavior = ReasoningContentBehavior.FillEmpty,
        responses_web_search: WebSearchBehavior = WebSearchBehavior.Drop,
        messages_web_search: WebSearchBehavior = WebSearchBehavior.Reject,
        thinking_max_tokens_upper_bound: int = DEFAULT_MAX_TOKENS_UPPER_BOUND,
        non_thinking_max_tokens_upper_bound: int = DEFAULT_MAX_TOKENS_UPPER_BOUND,
        special_tokens: SpecialTokens | None = None,
        model_versions_by_name: Mapping[str, ModelVersion] | None = None,
    ) -> None:
        self.default_thinking_mode = bool(default_thinking_mode)
        self.reasoning_content_behavior = _coerce_reasoning_behavior(
            reasoning_content_behavior)
        self.responses_web_search = _coerce_web_search(responses_web_search)
        self.messages_web_search = _coerce_web_search(messages_web_search)
        self.thinking_max_tokens_upper_bound = int(thinking_max_tokens_upper_bound)
        self.non_thinking_max_tokens_upper_bound = int(non_thinking_max_tokens_upper_bound)
        self.special_tokens = special_tokens if special_tokens is not None else SpecialTokens()
        if model_versions_by_name is None:
            self.model_versions_by_name = {
                "DeepSeek-V4-Pro": ModelVersion.DeepseekV4Pro,
                "DeepSeek-V4.1-Flash": ModelVersion.DeepseekV41Flash,
            }
        else:
            self.model_versions_by_name = {}
            for name, version in model_versions_by_name.items():
                if not isinstance(name, str) or not isinstance(version, ModelVersion):
                    raise TypeError("model_versions_by_name maps str to ModelVersion")
                self.model_versions_by_name[name] = version

    def _clone(self) -> "ConversionOptions":
        return ConversionOptions(
            default_thinking_mode=self.default_thinking_mode,
            reasoning_content_behavior=self.reasoning_content_behavior,
            responses_web_search=self.responses_web_search,
            messages_web_search=self.messages_web_search,
            thinking_max_tokens_upper_bound=self.thinking_max_tokens_upper_bound,
            non_thinking_max_tokens_upper_bound=self.non_thinking_max_tokens_upper_bound,
            special_tokens=self.special_tokens,
            model_versions_by_name=self.model_versions_by_name,
        )

    def with_model_alias(self, model: str, model_version: ModelVersion) -> "ConversionOptions":
        if not isinstance(model, str) or not isinstance(model_version, ModelVersion):
            raise TypeError("with_model_alias expects a model name and ModelVersion")
        clone = self._clone()
        clone.model_versions_by_name[model] = model_version
        return clone

    def with_model_versions_by_name(
            self, model_versions_by_name: Mapping[str, ModelVersion]) -> "ConversionOptions":
        if not isinstance(model_versions_by_name, Mapping):
            raise TypeError("model_versions_by_name must be a mapping")
        for name, version in model_versions_by_name.items():
            if not isinstance(name, str) or not isinstance(version, ModelVersion):
                raise TypeError("model_versions_by_name maps str to ModelVersion")
        clone = self._clone()
        clone.model_versions_by_name = dict(model_versions_by_name)
        return clone

    def with_default_thinking_mode(self, value: bool) -> "ConversionOptions":
        clone = self._clone()
        clone.default_thinking_mode = bool(value)
        return clone

    def with_reasoning_content_behavior(
            self, value: ReasoningContentBehavior) -> "ConversionOptions":
        clone = self._clone()
        clone.reasoning_content_behavior = _coerce_reasoning_behavior(value)
        return clone

    def with_responses_web_search(self, value: WebSearchBehavior) -> "ConversionOptions":
        clone = self._clone()
        clone.responses_web_search = _coerce_web_search(value)
        return clone

    def with_messages_web_search(self, value: WebSearchBehavior) -> "ConversionOptions":
        clone = self._clone()
        clone.messages_web_search = _coerce_web_search(value)
        return clone

    def with_thinking_max_tokens_upper_bound(self, value: int) -> "ConversionOptions":
        clone = self._clone()
        clone.thinking_max_tokens_upper_bound = int(value)
        return clone

    def with_non_thinking_max_tokens_upper_bound(self, value: int) -> "ConversionOptions":
        clone = self._clone()
        clone.non_thinking_max_tokens_upper_bound = int(value)
        return clone

    def with_special_tokens(self, special_tokens: SpecialTokens) -> "ConversionOptions":
        if not isinstance(special_tokens, SpecialTokens):
            raise TypeError("special_tokens must be a SpecialTokens")
        clone = self._clone()
        clone.special_tokens = special_tokens
        return clone

    def resolve_model_version(self, model: str) -> ModelVersion:
        version = self.model_versions_by_name.get(model)
        if version is None:
            names = ", ".join(sorted(self.model_versions_by_name))
            raise ConversionError(
                f"The supported API model names are {names}, but you passed {model}.")
        return version

    def resolve_max_tokens_upper_bound(self, thinking_mode: bool) -> int:
        if thinking_mode:
            return self.thinking_max_tokens_upper_bound
        return self.non_thinking_max_tokens_upper_bound


def _coerce_web_search(value: Any) -> WebSearchBehavior:
    if isinstance(value, WebSearchBehavior):
        return value
    raise TypeError("expected WebSearchBehavior")


def _coerce_reasoning_behavior(value: Any) -> ReasoningContentBehavior:
    if isinstance(value, ReasoningContentBehavior):
        return value
    raise TypeError("expected ReasoningContentBehavior")


@dataclass(frozen=True)
class OutputConstraint:
    """A decoding constraint for the inference backend.

    ``kind`` is one of ``json``, ``regex``, ``tool_call`` or
    ``tool_call_required`` and ``schema`` is the compact constraint string.
    """

    kind: str
    schema: str

    def __repr__(self) -> str:
        return f"OutputConstraint(kind={self.kind!r}, schema={self.schema!r})"


@dataclass(frozen=True)
class InferenceOptions:
    """Inference parameters extracted by protocol conversion."""

    max_tokens: int | None = None
    temperature: float | None = None
    top_p: float | None = None
    logprobs: bool = False
    top_logprobs: int | None = None
    seed: int | None = None
    output_constraint: OutputConstraint | None = None


# --------------------------------------------------------------------------- #
# Prompt
# --------------------------------------------------------------------------- #
class Prompt:
    """Prompt text that records explicit special-token ranges.

    Ranges are half-open ``(start, end)`` indices into the Python string.
    Ascending, disjoint ranges keep explicit control tokens apart from plain
    text, including a special-token spelling typed inside a message.
    """

    __slots__ = ("_text", "_ranges")

    def __init__(self, text: str = "") -> None:
        if not isinstance(text, str):
            raise TypeError("Prompt text must be a string")
        self._text = text
        self._ranges: list[tuple[int, int]] = []

    @classmethod
    def plain(cls, text: str) -> "Prompt":
        prompt = cls()
        prompt.push_plain(text)
        return prompt

    @classmethod
    def special(cls, token: str) -> "Prompt":
        prompt = cls()
        prompt.push_special(token)
        return prompt

    @classmethod
    def _from_parts(cls, text: str, ranges: Iterable[tuple[int, int]]) -> "Prompt":
        prompt = cls()
        prompt._text = text
        prompt._ranges = list(ranges)
        return prompt

    def push_plain(self, text: str) -> None:
        if not isinstance(text, str):
            raise TypeError("Prompt plain text must be a string")
        self._text += text

    def push_special(self, token: str) -> None:
        if not token:
            return
        start = len(self._text)
        self._text += token
        self._ranges.append((start, len(self._text)))

    def as_str(self) -> str:
        return self._text

    def __str__(self) -> str:
        return self._text

    def __repr__(self) -> str:
        return f"Prompt({self._text!r})"

    def __bool__(self) -> bool:
        return bool(self._text)

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, Prompt) and self._text == other._text
                and self._ranges == other._ranges)

    def is_empty(self) -> bool:
        return not self._text

    @property
    def special_ranges(self) -> list[tuple[int, int]]:
        return list(self._ranges)

    def split_off(self, at: int) -> "Prompt":
        if at < 0 or at > len(self._text):
            raise ValueError("split offset is out of bounds")
        if at == 0:
            suffix = Prompt._from_parts(self._text, self._ranges)
            self._text = ""
            self._ranges = []
            return suffix
        text = self._text[at:]
        self._text = self._text[:at]
        suffix_ranges: list[tuple[int, int]] = []
        prefix_ranges: list[tuple[int, int]] = []
        for start, end in self._ranges:
            if start >= at:
                suffix_ranges.append((start - at, end - at))
            elif end <= at:
                prefix_ranges.append((start, end))
            # A special token split by the boundary becomes plain text in both
            # parts, matching the Rust Prompt::split_off contract.
        self._ranges = prefix_ranges
        return Prompt._from_parts(text, suffix_ranges)

    def __iadd__(self, other: "Prompt") -> "Prompt":
        if not isinstance(other, Prompt):
            return NotImplemented
        offset = len(self._text)
        self._text += other._text
        self._ranges.extend((start + offset, end + offset)
                            for start, end in other._ranges)
        return self

    def __add__(self, other: "Prompt") -> "Prompt":
        result = Prompt._from_parts(self._text, self._ranges)
        result += other
        return result

    def copy(self) -> "Prompt":
        return Prompt._from_parts(self._text, self._ranges)

    @staticmethod
    def join(items: Iterable["Prompt"], separator: str = "") -> "Prompt":
        result = Prompt()
        for index, item in enumerate(items):
            if index:
                result.push_plain(separator)
            result += item
        return result


def _prompt_with_image_placeholders(
        text: str, image_count: int, image_token: str | None) -> Prompt:
    placeholder = (SpecialToken.Image.default_str()
                   if image_token is None else image_token)
    if not placeholder:
        raise ValueError("image_token must not be empty")
    if not isinstance(text, str):
        raise TypeError("message content must be a string")
    content = Prompt()
    cursor = 0
    for _ in range(image_count):
        found = text.find(placeholder, cursor)
        if found < 0:
            break
        content.push_plain(text[cursor:found])
        content.push_special(placeholder)
        cursor = found + len(placeholder)
    content.push_plain(text[cursor:])
    return content


# --------------------------------------------------------------------------- #
# Image sources and tool types
# --------------------------------------------------------------------------- #
_IMAGE_DETAILS = ("low", "high", "original", "auto")


def _parse_detail(value: str) -> str:
    if value not in _IMAGE_DETAILS:
        raise ValueError(
            f"invalid detail {value!r}; expected \"low\", \"high\", \"original\", or \"auto\"")
    return value


class ImageSource:
    """Base class of image sources supplied with a conversation."""

    def __init__(self, *, detail: str = "high", path: str = "") -> None:
        self._detail = _parse_detail(detail)
        self._path = str(path)

    @property
    def kind(self) -> str:
        raise NotImplementedError

    @property
    def detail(self) -> str:
        return self._detail

    @property
    def data_url(self) -> str | None:
        return None

    @property
    def url(self) -> str | None:
        return None

    @property
    def data(self) -> bytes | None:
        return None

    @property
    def path(self) -> str:
        return self._path

    def _with_path(self, path: str) -> "ImageSource":
        raise NotImplementedError

    def __eq__(self, other: object) -> bool:
        return (type(self) is type(other)
                and self._detail == other._detail
                and self._path == other._path
                and self.__dict__ == other.__dict__) if hasattr(self, "__dict__") else False

    def __hash__(self) -> int:
        return hash((type(self), self._detail, self._path, self.data_url,
                     self.url, self.data))


class DataUrlImageSource(ImageSource):
    def __init__(self, data_url: str, detail: str = "high", *, path: str = "") -> None:
        if not isinstance(data_url, str):
            raise TypeError("data_url must be a string")
        super().__init__(detail=detail, path=path)
        self._data_url = data_url

    @property
    def kind(self) -> str:
        return "data_url"

    @property
    def data_url(self) -> str:
        return self._data_url

    def _with_path(self, path: str) -> "DataUrlImageSource":
        return DataUrlImageSource(self._data_url, self._detail, path=path)

    def __repr__(self) -> str:
        return (f"DataUrlImageSource({self._data_url!r}, detail={self._detail!r}, "
                f"path={self._path!r})")


class UrlImageSource(ImageSource):
    def __init__(self, url: str, detail: str = "high", *, path: str = "") -> None:
        if not isinstance(url, str):
            raise TypeError("url must be a string")
        super().__init__(detail=detail, path=path)
        self._url = url

    @property
    def kind(self) -> str:
        return "url"

    @property
    def url(self) -> str:
        return self._url

    def _with_path(self, path: str) -> "UrlImageSource":
        return UrlImageSource(self._url, self._detail, path=path)

    def __repr__(self) -> str:
        return (f"UrlImageSource({self._url!r}, detail={self._detail!r}, "
                f"path={self._path!r})")


class BytesImageSource(ImageSource):
    def __init__(self, data: bytes | bytearray, detail: str = "high", *,
                 path: str = "") -> None:
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes")
        super().__init__(detail=detail, path=path)
        self._data = bytes(data)

    @property
    def kind(self) -> str:
        return "bytes"

    @property
    def data(self) -> bytes:
        return self._data

    def _with_path(self, path: str) -> "BytesImageSource":
        return BytesImageSource(self._data, self._detail, path=path)

    def __repr__(self) -> str:
        return (f"BytesImageSource(<{len(self._data)} bytes>, detail={self._detail!r}, "
                f"path={self._path!r})")


def is_http_url(url: str) -> bool:
    """Return whether a value starts with ``http`` ignoring ASCII case."""
    return url[:4].lower() == "http"


class ToolCall:
    """A historical tool call and its arguments serialized as JSON."""

    __slots__ = ("_id", "_name", "_arguments")

    def __init__(self, id: str, name: str, arguments: str) -> None:
        if not all(isinstance(v, str) for v in (id, name, arguments)):
            raise TypeError("ToolCall fields must be strings")
        self._id = id
        self._name = name
        self._arguments = arguments

    @property
    def id(self) -> str:
        return self._id

    @property
    def name(self) -> str:
        return self._name

    @property
    def arguments(self) -> str:
        return self._arguments

    def __repr__(self) -> str:
        return (f"ToolCall(id={self._id!r}, name={self._name!r}, "
                f"arguments={self._arguments!r})")

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, ToolCall) and self._id == other._id
                and self._name == other._name and self._arguments == other._arguments)

    def __hash__(self) -> int:
        return hash((self._id, self._name, self._arguments))


class ToolDefinition:
    """A client tool definition."""

    __slots__ = ("_name", "_description", "_parameters", "_strict", "_defer_loading")

    def __init__(self, name: str, description: str | None = None,
                 parameters: Any = None, strict: bool | None = None,
                 defer_loading: bool = False) -> None:
        if not isinstance(name, str):
            raise TypeError("tool name must be a string")
        if description is not None and not isinstance(description, str):
            raise TypeError("tool description must be a string or None")
        if strict is not None and not isinstance(strict, bool):
            raise TypeError("strict must be a bool or None")
        self._name = name
        self._description = description
        self._parameters = None if parameters is None else to_json_value(parameters)
        self._strict = strict
        self._defer_loading = bool(defer_loading)

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str | None:
        return self._description

    @property
    def parameters(self) -> Any:
        return copy.deepcopy(self._parameters)

    @property
    def strict(self) -> bool | None:
        return self._strict

    @property
    def defer_loading(self) -> bool:
        return self._defer_loading

    def _with_name(self, name: str) -> "ToolDefinition":
        return ToolDefinition(name, self._description, self._parameters, self._strict,
                              self._defer_loading)

    def _with_description(self, description: str | None) -> "ToolDefinition":
        return ToolDefinition(self._name, description, self._parameters, self._strict,
                              self._defer_loading)

    def _with_defer_loading(self, value: bool) -> "ToolDefinition":
        return ToolDefinition(self._name, self._description, self._parameters, self._strict,
                              value)

    def __repr__(self) -> str:
        return (f"ToolDefinition(name={self._name!r}, "
                f"description={self._description!r}, strict={self._strict!r})")

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, ToolDefinition)
                and self._name == other._name
                and self._description == other._description
                and self._parameters == other._parameters
                and self._strict == other._strict
                and self._defer_loading == other._defer_loading)


# --------------------------------------------------------------------------- #
# Messages
# --------------------------------------------------------------------------- #
class Message:
    """Base class of messages in a conversation."""

    _role = "message"

    def __init__(self, *, content: Prompt, image_sources: Iterable[ImageSource] = (),
                 tools: list[ToolDefinition] | None = None) -> None:
        self._content = content
        self._image_sources = list(image_sources)
        self._tools = None if tools is None else list(tools)

    @property
    def role(self) -> str:
        return self._role

    @property
    def content(self) -> str:
        return self._content.as_str() if isinstance(self._content, Prompt) else self._content

    def _content_prompt(self) -> Prompt:
        if isinstance(self._content, Prompt):
            return self._content
        return Prompt.plain(self._content)

    @property
    def prefix(self) -> bool:
        return False

    @property
    def reasoning_content(self) -> str | None:
        return None

    @property
    def tool_calls(self) -> list[ToolCall] | None:
        return None

    @property
    def tool_call_id(self) -> str | None:
        return None

    @property
    def image_sources(self) -> list[ImageSource]:
        return list(self._image_sources)

    @property
    def tools(self) -> list[ToolDefinition] | None:
        return None if self._tools is None else list(self._tools)

    def _with_image_sources(self, sources: list[ImageSource]) -> "Message":
        raise NotImplementedError


class SystemMessage(Message):
    _role = "system"

    def __init__(self, content: str, image_sources: Iterable[ImageSource] | None = None,
                 tools: Iterable[ToolDefinition] | None = None, *,
                 image_token: str | None = None) -> None:
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        sources = list(image_sources or [])
        super().__init__(
            content=_prompt_with_image_placeholders(content, len(sources), image_token),
            image_sources=sources,
            tools=None if tools is None else list(tools),
        )

    @classmethod
    def _from_prompt(cls, content: Prompt, image_sources: Iterable[ImageSource] = (),
                     tools: list[ToolDefinition] | None = None) -> "SystemMessage":
        obj = cls.__new__(cls)
        Message.__init__(obj, content=content, image_sources=image_sources, tools=tools)
        return obj

    def _with_image_sources(self, sources: list[ImageSource]) -> "SystemMessage":
        return SystemMessage._from_prompt(self._content_prompt(), sources, self.tools)

    def __repr__(self) -> str:
        return f"SystemMessage({self._content.as_str()!r})"


class UserMessage(Message):
    _role = "user"

    def __init__(self, content: str, image_sources: Iterable[ImageSource] | None = None, *,
                 image_token: str | None = None) -> None:
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        sources = list(image_sources or [])
        super().__init__(
            content=_prompt_with_image_placeholders(content, len(sources), image_token),
            image_sources=sources,
        )

    @classmethod
    def _from_prompt(cls, content: Prompt,
                     image_sources: Iterable[ImageSource] = ()) -> "UserMessage":
        obj = cls.__new__(cls)
        Message.__init__(obj, content=content, image_sources=image_sources)
        return obj

    def _with_image_sources(self, sources: list[ImageSource]) -> "UserMessage":
        return UserMessage._from_prompt(self._content_prompt(), sources)

    def __repr__(self) -> str:
        return (f"UserMessage({self._content.as_str()!r}, "
                f"image_sources={len(self._image_sources)})")


class AssistantMessage(Message):
    _role = "assistant"

    def __init__(self, content: str, reasoning_content: str | None = None,
                 tool_calls: Iterable[ToolCall] | None = None,
                 prefix: bool = False) -> None:
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        if reasoning_content is not None and not isinstance(reasoning_content, str):
            raise TypeError("reasoning_content must be a string or None")
        if prefix and not isinstance(prefix, bool):
            raise TypeError("prefix must be a bool")
        super().__init__(content=content)
        self._reasoning_content = reasoning_content
        self._tool_calls = None if tool_calls is None else list(tool_calls)
        self._prefix = bool(prefix)

    @classmethod
    def _from_prompt(cls, content: str, reasoning_content: str | None = None,
                     tool_calls: list[ToolCall] | None = None,
                     prefix: bool = False) -> "AssistantMessage":
        obj = cls(content, reasoning_content, tool_calls, prefix)
        return obj

    @property
    def content(self) -> str:
        return self._content

    @property
    def prefix(self) -> bool:
        return self._prefix

    @property
    def reasoning_content(self) -> str | None:
        return self._reasoning_content

    @property
    def tool_calls(self) -> list[ToolCall] | None:
        if self._tool_calls is None:
            return None
        return list(self._tool_calls)

    def _with_reasoning(self, value: str | None) -> "AssistantMessage":
        return AssistantMessage(self._content, value, self._tool_calls, self._prefix)

    def _with_image_sources(self, sources: list[ImageSource]) -> "AssistantMessage":
        return self

    def __repr__(self) -> str:
        return (f"AssistantMessage({self._content!r}, "
                f"reasoning_content={self._reasoning_content is not None}, "
                f"tool_calls={0 if self._tool_calls is None else len(self._tool_calls)}, "
                f"prefix={self._prefix})")


class ToolMessage(Message):
    _role = "tool"

    def __init__(self, content: str, tool_call_id: str | None = None,
                 image_sources: Iterable[ImageSource] | None = None, *,
                 image_token: str | None = None) -> None:
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        if tool_call_id is not None and not isinstance(tool_call_id, str):
            raise TypeError("tool_call_id must be a string or None")
        sources = list(image_sources or [])
        super().__init__(
            content=_prompt_with_image_placeholders(content, len(sources), image_token),
            image_sources=sources,
        )
        self._tool_call_id = tool_call_id

    @classmethod
    def _from_prompt(cls, content: Prompt, tool_call_id: str | None = None,
                     image_sources: Iterable[ImageSource] = ()) -> "ToolMessage":
        obj = cls.__new__(cls)
        Message.__init__(obj, content=content, image_sources=image_sources)
        obj._tool_call_id = tool_call_id
        return obj

    @property
    def tool_call_id(self) -> str | None:
        return self._tool_call_id

    def _with_image_sources(self, sources: list[ImageSource]) -> "ToolMessage":
        return ToolMessage._from_prompt(self._content_prompt(), self._tool_call_id, sources)

    def __repr__(self) -> str:
        return (f"ToolMessage({self._content.as_str()!r}, "
                f"tool_call_id={self._tool_call_id!r}, "
                f"image_sources={len(self._image_sources)})")


class LatestReminderMessage(Message):
    _role = "latest_reminder"

    def __init__(self, content: str) -> None:
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        super().__init__(content=Prompt.plain(content))

    @classmethod
    def _from_content(cls, content: str) -> "LatestReminderMessage":
        return cls(content)

    @property
    def content(self) -> str:
        return self._content.as_str()

    def _with_image_sources(self, sources: list[ImageSource]) -> "LatestReminderMessage":
        return self

    def __repr__(self) -> str:
        return f"LatestReminderMessage({self._content.as_str()!r})"


def _parse_tool_choice(value: str) -> str:
    if value not in ("auto", "none", "required"):
        raise ValueError(
            f"invalid tool_choice {value!r}; expected \"auto\", \"none\", or \"required\"")
    return value


def _parse_reasoning_effort(value: str) -> str:
    if value not in ("low", "high", "xhigh", "max"):
        raise ValueError(
            f"invalid reasoning_effort {value!r}; expected \"low\", \"high\", \"xhigh\", or \"max\"")
    return value


def _resolve_response_format(response_format: str, response_schema: Any,
                             response_regex: str | None) -> tuple[str, Any, str | None]:
    if response_format not in ("text", "json_object"):
        raise ValueError(
            f"invalid response_format {response_format!r}; expected \"text\" or \"json_object\"")
    if response_schema is not None and response_regex is not None:
        raise ValueError("response_schema and response_regex cannot be combined")
    if response_schema is not None:
        if response_format != "text":
            raise ValueError(
                f"response_format {response_format!r} cannot be combined with "
                "response_schema or response_regex")
        schema = to_json_value(response_schema)
        return "json_schema", schema, None
    if response_regex is not None:
        if not isinstance(response_regex, str):
            raise TypeError("response_regex must be a string")
        if response_format != "text":
            raise ValueError(
                f"response_format {response_format!r} cannot be combined with "
                "response_schema or response_regex")
        return "regex", None, response_regex
    return response_format, None, None


@dataclass(frozen=True)
class ResponseFormatSpec:
    kind: str
    schema: Any = None
    regex: str | None = None


class Conversation:
    """A conversation and its prompt configuration."""

    def __init__(
        self,
        messages: Iterable[Message] | None = None,
        *,
        thinking_mode: bool = True,
        tools: Iterable[ToolDefinition] | None = None,
        tool_choice: str = "auto",
        reasoning_effort: str | None = None,
        response_format: str = "text",
        response_schema: Any = None,
        response_regex: str | None = None,
    ) -> None:
        msgs = list(messages or [])
        if not all(isinstance(m, Message) for m in msgs):
            raise TypeError("messages must contain Message instances")
        tool_list = list(tools or [])
        if not all(isinstance(t, ToolDefinition) for t in tool_list):
            raise TypeError("tools must contain ToolDefinition instances")
        fmt, schema, regex = _resolve_response_format(
            response_format, response_schema, response_regex)
        self._messages = msgs
        self._thinking_mode = bool(thinking_mode)
        self._tools = tool_list
        self._tool_choice = _parse_tool_choice(tool_choice)
        self._reasoning_effort = (None if reasoning_effort is None
                                  else _parse_reasoning_effort(reasoning_effort))
        self._response_format = fmt
        self._response_schema = schema
        self._response_regex = regex

    @property
    def messages(self) -> list[Message]:
        return list(self._messages)

    @property
    def thinking_mode(self) -> bool:
        return self._thinking_mode

    @property
    def tools(self) -> list[ToolDefinition]:
        return list(self._tools)

    @property
    def tool_choice(self) -> str:
        return self._tool_choice

    @property
    def reasoning_effort(self) -> str | None:
        return self._reasoning_effort

    @property
    def response_format(self) -> str:
        return self._response_format

    @property
    def response_schema(self) -> Any:
        return copy.deepcopy(self._response_schema) if self._response_schema is not None else None

    @property
    def response_regex(self) -> str | None:
        return self._response_regex

    def response_format_spec(self) -> ResponseFormatSpec:
        return ResponseFormatSpec(self._response_format, self._response_schema,
                                  self._response_regex)

    def _with_messages(self, messages: list[Message]) -> "Conversation":
        return Conversation(
            messages,
            thinking_mode=self._thinking_mode,
            tools=self._tools,
            tool_choice=self._tool_choice,
            reasoning_effort=self._reasoning_effort,
            response_format=("text" if self._response_format in ("json_schema", "regex")
                             else self._response_format),
            response_schema=(self._response_schema
                             if self._response_format == "json_schema" else None),
            response_regex=(self._response_regex
                            if self._response_format == "regex" else None),
        )

    def __repr__(self) -> str:
        return (f"Conversation(messages={len(self._messages)}, "
                f"thinking_mode={self._thinking_mode}, tools={len(self._tools)}, "
                f"tool_choice={self._tool_choice!r}, "
                f"reasoning_effort={self._reasoning_effort!r}, "
                f"response_format={self._response_format!r})")


@dataclass(frozen=True)
class RenderedPrompt:
    """A rendered prompt and the image sources its placeholders refer to."""

    prompt: str
    special_ranges: list[tuple[int, int]] = field(default_factory=list)
    image_sources: list[ImageSource] = field(default_factory=list)

    def __repr__(self) -> str:
        return (f"RenderedPrompt(prompt=<{len(self.prompt)} characters>, "
                f"image_sources={len(self.image_sources)})")


__all__ = [
    "AssistantMessage", "BytesImageSource", "CalcResizeError", "Conversation",
    "ConversionError", "ConversionOptions", "DataUrlImageSource", "IMAGE_SPECIAL_TOKEN_ID",
    "ImageError", "ImageSource", "InferenceOptions", "LatestReminderMessage",
    "Message", "ModelVersion", "OutputConstraint", "Prompt", "ReasoningContentBehavior",
    "RenderedPrompt", "ResponseFormatSpec", "SpecialToken", "SpecialTokens",
    "SystemMessage", "ToolCall", "ToolDefinition", "ToolMessage", "UNSUPPORTED_DOCUMENT_PLACEHOLDER",
    "UNSUPPORTED_FILE_ERROR_MESSAGE", "UNSUPPORTED_IMAGE_ERROR_MESSAGE",
    "UNSUPPORTED_IMAGE_PLACEHOLDER", "UrlImageSource", "UserMessage", "WebSearchBehavior",
    "is_http_url", "stringify_python_style", "stringify_spaced", "to_json_value",
]
