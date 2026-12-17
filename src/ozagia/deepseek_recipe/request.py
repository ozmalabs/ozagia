"""Protocol request conversion into the shared DeepSeek conversation format.

Supports Chat Completions, Anthropic Messages and OpenAI Responses request
shapes.  Conversion validates supported fields, normalizes strict tool schemas,
resolves thinking mode and reasoning effort, selects output constraints and
builds the prompt parsing options.
"""
from __future__ import annotations

import base64
import binascii
import copy
import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from .core import (
    AssistantMessage,
    Conversation,
    ConversionError,
    ConversionOptions,
    DataUrlImageSource,
    ImageSource,
    InferenceOptions,
    LatestReminderMessage,
    Message,
    ModelVersion,
    OutputConstraint,
    Prompt,
    ReasoningContentBehavior,
    SpecialToken,
    SystemMessage,
    ToolCall,
    ToolDefinition,
    ToolMessage,
    UNSUPPORTED_DOCUMENT_PLACEHOLDER,
    UNSUPPORTED_FILE_ERROR_MESSAGE,
    UNSUPPORTED_IMAGE_ERROR_MESSAGE,
    UNSUPPORTED_IMAGE_PLACEHOLDER,
    UrlImageSource,
    UserMessage,
    WebSearchBehavior,
    is_http_url,
    stringify_spaced,
    to_json_value,
)
from .responses import (
    ChatCompletionChunkGenerator,
    MessagesChunkGenerator,
    ResponsesChunkGenerator,
    ResponsesEcho,
)
from .stream import ParsingOptions, ThinkingInitialStage

MAX_TOOL_NAME_LEN = 128
_APPLY_PATCH_DESCRIPTION = 'Use the `apply_patch` tool to edit files.\nYour patch language is a stripped‑down, file‑oriented diff format designed to be easy to parse and safe to apply. You can think of it as a high‑level envelope:\n\n*** Begin Patch\n[ one or more file sections ]\n*** End Patch\n\nWithin that envelope, you get a sequence of file operations.\nYou MUST include a header to specify the action you are taking.\nEach operation starts with one of three headers:\n\n*** Add File: <path> - create a new file. Every following line is a + line (the initial contents).\n*** Delete File: <path> - remove an existing file. Nothing follows.\n*** Update File: <path> - patch an existing file in place (optionally with a rename).\n\nMay be immediately followed by *** Move to: <new path> if you want to rename the file.\nThen one or more “hunks”, each introduced by @@ (optionally followed by a hunk header).\nWithin a hunk each line starts with:\n\nFor instructions on [context_before] and [context_after]:\n- By default, show 3 lines of code immediately above and 3 lines immediately below each change. If a change is within 3 lines of a previous change, do NOT duplicate the first change’s [context_after] lines in the second change’s [context_before] lines.\n- If 3 lines of context is insufficient to uniquely identify the snippet of code within the file, use the @@ operator to indicate the class or function to which the snippet belongs. For instance, we might have:\n@@ class BaseClass\n[3 lines of pre-context]\n- [old_code]\n+ [new_code]\n[3 lines of post-context]\n\n- If a code block is repeated so many times in a class or function such that even a single `@@` statement and 3 lines of context cannot uniquely identify the snippet of code, you can use multiple `@@` statements to jump to the right context. For instance:\n\n@@ class BaseClass\n@@ \t def method():\n[3 lines of pre-context]\n- [old_code]\n+ [new_code]\n[3 lines of post-context]\n\nThe full grammar definition is below:\nPatch := Begin { FileOp } End\nBegin := "*** Begin Patch" NEWLINE\nEnd := "*** End Patch" NEWLINE\nFileOp := AddFile | DeleteFile | UpdateFile\nAddFile := "*** Add File: " path NEWLINE { "+" line NEWLINE }\nDeleteFile := "*** Delete File: " path NEWLINE\nUpdateFile := "*** Update File: " path NEWLINE [ MoveTo ] { Hunk }\nMoveTo := "*** Move to: " newPath NEWLINE\nHunk := "@@" [ header ] NEWLINE { HunkLine } [ "*** End of File" NEWLINE ]\nHunkLine := (" " | "-" | "+") text NEWLINE\n\nA full patch can combine several operations:\n\n*** Begin Patch\n*** Add File: hello.txt\n+Hello world\n*** Update File: src/app.py\n*** Move to: src/main.py\n@@ def greet():\n-print("Hi")\n+print("Hello, world!")\n*** Delete File: obsolete.txt\n*** End Patch\n\nIt is important to remember:\n\n- You must include a header with your intended action (Add/Delete/Update)\n- You must prefix new lines with `+` even when creating a new file\n- File references can only be relative, NEVER ABSOLUTE.\n'
MAX_STOP_SEQUENCES = 16
_MAX_IMAGE_URL_LEN = 8192


def _err(message: str) -> ConversionError:
    return ConversionError(message)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# --------------------------------------------------------------------------- #
# Image validation helpers
# --------------------------------------------------------------------------- #
_MEDIA_TYPES = {
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/png": "image/png",
    "image/gif": "image/gif",
    "image/webp": "image/webp",
}


def _normalize_base64_padding(data: str) -> str:
    if not data.endswith("="):
        return data
    unpadded_len = len(data.rstrip("="))
    remainder = unpadded_len % 4
    if remainder == 1:
        return data
    return data.rstrip("=") + "=" * ((4 - remainder) % 4)


def _validate_data_url_sources(sources: list[ImageSource], path: str) -> None:
    for source in sources:
        if not isinstance(source, DataUrlImageSource):
            continue
        data_url = source.data_url
        unsupported_format = f"{path}: Unsupported image_url format"
        if "base64," not in data_url:
            raise _err(unsupported_format)
        try:
            header, body = data_url.split(",", 1)
        except ValueError:
            raise _err(unsupported_format) from None
        if not header.startswith("data:"):
            raise _err(unsupported_format)
        meta = header[5:]
        parts = [part.strip() for part in meta.split(";")]
        mime = (parts[0] if parts else "").lower()
        if "base64" not in [part.lower() for part in parts[1:]]:
            raise _err(unsupported_format)
        if mime not in _MEDIA_TYPES:
            raise _err(f"{path}: {UNSUPPORTED_IMAGE_ERROR_MESSAGE}")
        try:
            base64.b64decode(body, validate=True)
        except (binascii.Error, ValueError):
            raise _err(f"{path}: Invalid base64 data") from None


def _external_image_source(url: str, path: str, image_path: str) -> ImageSource:
    if not is_http_url(url):
        raise _err(f"{path}: invalid url: {url!r}")
    if len(url.encode("utf-8")) > _MAX_IMAGE_URL_LEN:
        raise _err(
            f"{path}: external link length {len(url.encode('utf-8'))} too long, max "
            f"link length {_MAX_IMAGE_URL_LEN}. Consider passing file data directly "
            "with base64 data url instead.")
    return UrlImageSource(url, path=image_path)


def _image_url_source(url: str, detail: str | None, image_path: str,
                      too_long: Any) -> ImageSource:
    detail = detail or "high"
    if is_http_url(url):
        if len(url.encode("utf-8")) > _MAX_IMAGE_URL_LEN:
            raise _err(too_long(len(url.encode("utf-8"))))
        return UrlImageSource(url, detail, path=image_path)
    return DataUrlImageSource(url, detail, path=image_path)


def _base64_image_source(media_type: str, data: str, path: str,
                         image_path: str) -> DataUrlImageSource:
    mime = _MEDIA_TYPES.get(media_type)
    if mime is None:
        raise _err(f"{path}: {UNSUPPORTED_IMAGE_ERROR_MESSAGE}")
    normalized = _normalize_base64_padding(data)
    try:
        base64.b64decode(normalized, validate=True)
    except (binascii.Error, ValueError):
        raise _err(f"{path}: base64 decode error") from None
    return DataUrlImageSource(f"data:{mime};base64,{normalized}", path=image_path)


def _file_data_image_source(file_data: str, path: str) -> DataUrlImageSource:
    invalid = f"{path}: file_data is not a valid base64 data url"
    if "base64," not in file_data or not file_data.startswith("data:"):
        raise _err(invalid)
    header, body = file_data.split(",", 1)
    meta = header[5:]
    parts = [part.strip() for part in meta.split(";")]
    mime = (parts[0] if parts else "").lower()
    if mime not in _MEDIA_TYPES:
        raise _err(f"{path}: {UNSUPPORTED_FILE_ERROR_MESSAGE}")
    try:
        base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        raise _err(invalid) from None
    return DataUrlImageSource(file_data, "high", path=path)


# --------------------------------------------------------------------------- #
# Schema validation and normalization
# --------------------------------------------------------------------------- #
_SIMPLE_TYPES = ("string", "number", "integer", "boolean", "null")


def _validate_schema_shape(schema: Any) -> None:
    if not isinstance(schema, dict):
        raise ValueError("schema must be an object")
    if "type" in schema:
        schema_type = schema["type"]
        if isinstance(schema_type, list):
            if not schema_type or not all(item in _SIMPLE_TYPES for item in schema_type):
                raise ValueError("invalid type array")
        elif schema_type not in ("object", "array", "string", "number",
                                 "integer", "boolean", "null"):
            raise ValueError(f"invalid type {schema_type!r}")
        if schema_type == "object":
            props = schema.get("properties", {})
            if not isinstance(props, dict):
                raise ValueError("properties must be an object")
            for value in props.values():
                _validate_schema_shape(value)
        if schema_type == "array":
            if "items" not in schema:
                raise ValueError("array items is required")
            _validate_schema_shape(schema["items"])
    elif "anyOf" in schema:
        items = schema["anyOf"]
        if not isinstance(items, list) or not items:
            raise ValueError("anyOf must be a non-empty array")
        for item in items:
            _validate_schema_shape(item)
    elif "$ref" in schema:
        if not isinstance(schema["$ref"], str):
            raise ValueError("$ref must be a string")
    else:
        raise ValueError("one of `type`, `anyOf`, `$ref` field is required")


def _validate_schema(schema: Any) -> None:
    _validate_schema_shape(schema)


def _normalize_strict_node(node: Any, allow_empty_object: bool) -> dict[str, Any]:
    if not isinstance(node, dict):
        raise _err("one of `type`, `anyOf`, `$ref` field is required")
    if "$ref" in node and "type" not in node and "anyOf" not in node:
        if not isinstance(node["$ref"], str):
            raise _err("one of `type`, `anyOf`, `$ref` field is required")
        return {"$ref": node["$ref"]}
    if "anyOf" in node and "type" not in node:
        items = node["anyOf"]
        if not isinstance(items, list):
            raise _err("one of `type`, `anyOf`, `$ref` field is required")
        result: dict[str, Any] = {"anyOf": [_normalize_strict_node(item, False)
                                            for item in items]}
        if "description" in node:
            result["description"] = node["description"]
        return result
    if "type" not in node:
        raise _err("one of `type`, `anyOf`, `$ref` field is required")
    schema_type = node["type"]
    if isinstance(schema_type, list):
        if not all(item in _SIMPLE_TYPES for item in schema_type):
            raise _err("one of `type`, `anyOf`, `$ref` field is required")
        result = {"type": list(schema_type)}
        if "description" in node:
            result["description"] = node["description"]
        return result
    if schema_type == "object":
        properties = copy.deepcopy(node.get("properties") or {})
        if not isinstance(properties, dict):
            raise _err("one of `type`, `anyOf`, `$ref` field is required")
        if not allow_empty_object and not properties:
            raise _err("An object with no properties is not allowed.")
        normalized_props = {key: _normalize_strict_node(value, False)
                            for key, value in properties.items()}
        result = {"type": "object", "properties": normalized_props}
        required = node.get("required")
        if required is not None:
            if not isinstance(required, list) or not all(
                    isinstance(key, str) for key in required):
                raise _err("one of `type`, `anyOf`, `$ref` field is required")
            seen: set[str] = set()
            for key in required:
                if key not in normalized_props:
                    raise _err(f"Required property '{key}' not found in object")
                if key in seen:
                    raise _err(f"Duplicate required property '{key}'")
                seen.add(key)
            if len(seen) != len(normalized_props):
                raise _err("Required properties must match all properties in the object")
        if node.get("additionalProperties") is True:
            raise _err("additionalProperties should not be true")
        result["additionalProperties"] = False
        result["required"] = list(normalized_props.keys())
        if "description" in node:
            result["description"] = node["description"]
        defs = node.get("$def")
        if isinstance(defs, dict):
            result["$def"] = {key: _normalize_strict_node(value, False)
                              for key, value in defs.items()}
        return result
    allowed: dict[str, tuple[str, ...]] = {
        "string": ("description", "pattern", "format", "enum"),
        "number": ("description", "const", "default", "minimum", "maximum",
                   "exclusiveMinimum", "exclusiveMaximum", "multipleOf"),
        "integer": ("description", "const", "default", "minimum", "maximum",
                    "exclusiveMinimum", "exclusiveMaximum", "multipleOf"),
        "boolean": ("description",),
        "null": ("description",),
    }
    if schema_type == "array":
        if "items" not in node:
            raise _err("one of `type`, `anyOf`, `$ref` field is required")
        result = {"type": "array", "items": _normalize_strict_node(node["items"], False)}
        if "description" in node:
            result["description"] = node["description"]
        return result
    if schema_type in allowed:
        result = {"type": schema_type}
        for key in allowed[schema_type]:
            if key in node:
                result[key] = node[key]
        return result
    raise _err("one of `type`, `anyOf`, `$ref` field is required")


def _normalize_strict_schema(schema: Any, allow_empty_object: bool,
                             top_level_error: str,
                             deserialize_prefix: str) -> dict[str, Any]:
    try:
        result = _normalize_strict_node(schema, allow_empty_object)
    except ConversionError as exc:
        text = str(exc)
        if text == "one of `type`, `anyOf`, `$ref` field is required":
            raise _err(f"{deserialize_prefix}{text}") from None
        raise
    if not (result.get("type") == "object"):
        raise _err(top_level_error)
    return result


def _validate_response_schema(schema: Any, strict: bool | None) -> dict[str, Any]:
    if strict is True:
        return _normalize_strict_schema(
            schema, False, "The top level of the json schema must be an object.",
            "Invalid json schema: ")
    try:
        _validate_schema(schema)
    except ValueError as exc:
        raise _err(f"Invalid json schema: {exc}") from None
    return copy.deepcopy(schema)


def _normalize_tool_parameters(name: str, parameters: Any,
                               strict: bool | None) -> dict[str, Any]:
    if strict is True:
        schema = parameters if parameters is not None else {
            "type": "object", "properties": {}, "required": [],
            "additionalProperties": False}
        return _normalize_strict_schema(
            schema, True,
            "The top level of the function parameters schema must be an object.",
            "Invalid tool parameters schema : ")
    if parameters is None:
        return {}
    try:
        _validate_schema(parameters)
    except ValueError as exc:
        raise _err(f"Invalid schema for function '{name}': {exc}") from None
    schema_type = parameters.get("type", None)
    if schema_type != "object":
        rendered = "null" if schema_type is None else json.dumps(schema_type)
        raise _err(
            f"Invalid schema for function '{name}': schema must be a JSON Schema of "
            f"'type: \"object\"', got 'type: {rendered}'.")
    return copy.deepcopy(parameters)


# --------------------------------------------------------------------------- #
# Common conversion helpers
# --------------------------------------------------------------------------- #
def _parse_tool_choice_request(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        if value not in ("auto", "none", "required"):
            raise ValueError("expected one of `none`, `auto`, `required` or a tool")
        return value
    if isinstance(value, dict):
        return "named"
    raise ValueError("expected one of `none`, `auto`, `required` or a tool")


def _validate_tool_name(name: str, path: str) -> None:
    if not isinstance(name, str):
        raise _err(f"Invalid '{path}.name': expected a string")
    if name == "":
        raise _err(
            f"Invalid '{path}.name': empty string. Expected a string with minimum "
            "length 1, but got an empty string instead.")
    if len(name.encode("utf-8")) > MAX_TOOL_NAME_LEN:
        raise _err(
            f"Invalid '{path}.name': string too long. Expected a string with maximum "
            f"length {MAX_TOOL_NAME_LEN}, but got a string with length "
            f"{len(name.encode('utf-8'))} instead.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise _err(
            f"Invalid '{path}.name': string does not match pattern. Expected a "
            "string that matches the pattern '^[a-zA-Z0-9_-]+$'.")


@dataclass
class _ToolDeclaration:
    name: str
    description: str | None
    parameters: Any
    strict: bool | None = None
    defer_loading: bool = False


def _convert_client_tools(
        declarations: list[_ToolDeclaration], choice: str | None,
        thinking_mode: bool, *, named: str | None = None
) -> tuple[list[ToolDefinition], str]:
    names: set[str] = set()
    definitions: list[ToolDefinition] = []
    for declaration in declarations:
        if declaration.name in names:
            raise _err("Tool names must be unique.")
        names.add(declaration.name)
        parameters = _normalize_tool_parameters(
            declaration.name, declaration.parameters, declaration.strict)
        definitions.append(ToolDefinition(
            declaration.name, declaration.description, parameters,
            declaration.strict, declaration.defer_loading))
    required = False
    if choice == "named":
        if named not in names:
            raise _err(
                f"Invalid value for 'tool_call': no function named '{named}' was "
                "specified in the 'tools' parameter.")
        definitions = [tool for tool in definitions if tool.name == named]
        required = True
    elif choice == "required":
        required = True
    if required and thinking_mode:
        raise _err("Thinking mode does not support this tool_choice")
    return definitions, ("required" if required else "auto")


def _normalize_message_tools(messages: list[Message],
                             tools: list[ToolDefinition]) -> list[Message]:
    by_name = {tool.name: tool for tool in tools}
    result: list[Message] = []
    for message in messages:
        if isinstance(message, SystemMessage) and message.tools is not None:
            kept = [by_name[tool.name] for tool in message.tools if tool.name in by_name]
            if message.content or kept:
                result.append(SystemMessage._from_prompt(
                    message._content_prompt(), message.image_sources, kept))
        else:
            result.append(message)
    return result


def _resolve_thinking_mode(default_thinking: bool, thinking_type: str | None,
                           effort: str | None) -> tuple[bool, str | None]:
    if thinking_type == "enabled" or thinking_type == "adaptive":
        thinking = True
    elif thinking_type == "disabled":
        thinking = False
    elif effort == "none":
        thinking = False
    elif effort is not None:
        thinking = True
    else:
        thinking = default_thinking
    reasoning_effort = None
    if thinking:
        mapping = {
            None: "high",
            "none": None,
            "minimal": "low",
            "low": "low",
            "medium": "high",
            "high": "high",
            "xhigh": "xhigh",
            "ultra": "max",
            "max": "max",
        }
        reasoning_effort = mapping.get(effort, "high")
    return thinking, reasoning_effort


def _normalize_reasoning_content(
        messages: list[Message], thinking_mode: bool, has_tools: bool,
        behavior: ReasoningContentBehavior, error_message: str) -> list[Message]:
    last_user_index = None
    for index, message in enumerate(messages):
        if isinstance(message, UserMessage):
            last_user_index = index
    result: list[Message] = []
    for index, message in enumerate(messages):
        if not isinstance(message, AssistantMessage):
            result.append(message)
            continue
        if not thinking_mode:
            result.append(AssistantMessage(
                message.content, None, message.tool_calls, message.prefix))
            continue
        if message.reasoning_content is not None:
            result.append(message)
            continue
        required = last_user_index is None or index > last_user_index
        empty_thinking = any(
            _is_empty_thinking_tool_call_id(call.id)
            for call in (message.tool_calls or []))
        must_be_passed_back = (
            required and not empty_thinking
            and (message.tool_calls is not None or has_tools))
        if must_be_passed_back and behavior is ReasoningContentBehavior.Reject:
            raise _err(error_message)
        result.append(AssistantMessage(
            message.content, "", message.tool_calls, message.prefix))
    return result


def _is_empty_thinking_tool_call_id(value: str) -> bool:
    return ((value.isascii() and len(value) > 10 and value[8:11] == "ET_")
            or (value.isascii() and len(value) > 7 and value[6:8] == "ET"))


def _contains_json_instruction(messages: list[Message]) -> bool:
    return any("json" in message.content.lower() for message in messages)


def _validate_stop_sequences(stop_sequences: list[str]) -> None:
    if len(stop_sequences) > MAX_STOP_SEQUENCES:
        raise _err(f"Stop string array too long: {len(stop_sequences)}")
    for index, value in enumerate(stop_sequences):
        if value == "":
            raise _err(
                f"Invalid 'stop[{index}]': empty string. Expected a string with "
                "minimum length 1, but got an empty string instead.")


def _validate_stop_sequence(stop: str) -> None:
    if stop == "":
        raise _err(
            "Invalid 'stop': empty string. Expected a string with minimum length "
            "1, but got an empty string instead.")


@dataclass
class _RawInference:
    thinking_mode: bool
    n: Any = None
    presence_penalty: Any = None
    frequency_penalty: Any = None
    temperature: Any = None
    top_p: Any = None
    logprobs: Any = None
    top_logprobs: Any = None
    max_tokens: Any = None
    clamp_max_tokens: bool = False
    seed: Any = None

    def build(self, upper_bound: int) -> InferenceOptions:
        if self.n is not None and self.n != 1:
            raise _err("Invalid n value (currently only n = 1 is supported)")
        for name, value in (("presence_penalty", self.presence_penalty),
                            ("frequency_penalty", self.frequency_penalty)):
            if value is not None and not (-2.0 <= float(value) <= 2.0):
                raise _err(
                    f"Invalid {name} value, the valid range of {name} is [-2, 2]")
        if self.temperature is not None and not (0.0 <= float(self.temperature) <= 2.0):
            raise _err(
                "Invalid temperature value, the valid range of temperature is [0, 2]")
        if self.top_p is not None:
            value = float(self.top_p)
            if not (value > 0.0 and value <= 1.0):
                raise _err("Invalid top_p value, the valid range of top_p is (0, 1.0]")
        logprobs = self.logprobs is True
        if self.top_logprobs is not None:
            if not logprobs:
                raise _err(
                    "Invalid top_logprobs and logprobs value, logprobs must be set "
                    "to true if top_logprobs is used.")
            if not (0 <= self.top_logprobs <= 20):
                raise _err(
                    "Invalid top_logprobs value, the valid range of top_logprobs is "
                    "[0, 20].")
        max_tokens = self.max_tokens
        if max_tokens is not None:
            if self.clamp_max_tokens:
                max_tokens = min(max_tokens, upper_bound)
            if not (1 <= max_tokens <= upper_bound):
                raise _err(
                    f"Invalid max_tokens value, the valid range of max_tokens is "
                    f"[1, {upper_bound}]")
        if self.seed is not None and not (0 <= self.seed < (1 << 63)):
            raise _err("Invalid seed value, the valid range of seed is [0, 2^63)")
        return InferenceOptions(
            max_tokens=max_tokens,
            temperature=(1.0 if self.thinking_mode
                         else (float(self.temperature) if self.temperature is not None
                               else 1.0)),
            top_p=(float(self.top_p) if self.top_p is not None else None),
            logprobs=logprobs,
            top_logprobs=self.top_logprobs,
            seed=self.seed,
        )


def _resolve_output_constraint(
        tools: list[ToolDefinition], tool_choice: str,
        response_format: Any,
        has_response_format: bool) -> OutputConstraint | None:
    if isinstance(response_format, tuple):
        kind, schema, regex = response_format
    else:
        kind = response_format.kind
        schema = response_format.schema
        regex = response_format.regex
    if tools and tool_choice != "none":
        if any(tool.strict is True for tool in tools):
            if any(tool.strict is not True for tool in tools):
                raise _err("Cannot use strict tool with non-strict tool in the same request")
            if has_response_format:
                raise _err("response_format should not be used with tools")
        payload = []
        for tool in tools:
            definition: dict[str, Any] = {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                    "strict": tool.strict,
                },
            }
            if tool.defer_loading:
                definition["defer_loading"] = True
            payload.append(definition)
        constraint_kind = "tool_call_required" if tool_choice == "required" else "tool_call"
        return OutputConstraint(constraint_kind, json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")))
    if kind == "json_object":
        return OutputConstraint("json", "")
    if kind == "json_schema":
        return OutputConstraint("json", json.dumps(
            schema, ensure_ascii=False, separators=(",", ":")))
    if kind == "regex":
        return OutputConstraint("regex", regex or "")
    return None


def _thinking_initial_stage(messages: list[Message]) -> ThinkingInitialStage:
    if messages and isinstance(messages[-1], AssistantMessage) and messages[-1].prefix:
        last = messages[-1]
        if last.content:
            return ThinkingInitialStage.ContentContinuation
        if last.reasoning_content:
            return ThinkingInitialStage.ReasoningContinuation
        return ThinkingInitialStage.ReasoningStart
    return ThinkingInitialStage.ReasoningStart


@dataclass
class ResponseOptions:
    include_usage: bool = False
    custom_tool_names: set[str] = field(default_factory=set)
    client_tool_search: bool = False
    namespace_tool_map: dict[str, tuple[str, str]] | None = None
    responses_echo: ResponsesEcho | None = None


@dataclass
class ConversationRequest:
    conversation: Conversation
    model_version: ModelVersion
    inference_options: InferenceOptions = field(default_factory=InferenceOptions)
    parsing_options: ParsingOptions = field(default_factory=ParsingOptions)
    stream: bool = False
    response_options: ResponseOptions = field(default_factory=ResponseOptions)

    def resolve_max_tokens(self, prompt_tokens: int, context_limit: int) -> int:
        requested = self.inference_options.max_tokens or 0
        total = prompt_tokens + requested
        if total > context_limit:
            raise _err(
                f"This model's maximum context length is {context_limit} tokens. "
                f"However, you requested {total} tokens ({prompt_tokens} in the "
                f"messages, {requested} in the completion). Please reduce the length "
                "of the messages or completion.")
        if not self.conversation.thinking_mode:
            default = 8192
        elif self.conversation.reasoning_effort == "max":
            default = 131072
        else:
            default = 65536
        remaining = context_limit - prompt_tokens
        return max(1, min(self.inference_options.max_tokens or default, remaining))


def _decode_json_body(body: Any) -> dict[str, Any]:
    if isinstance(body, str):
        try:
            value = json.loads(body)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"invalid JSON request: {exc}") from exc
        value = to_json_value(value)
    elif isinstance(body, (bytes, bytearray)):
        try:
            value = json.loads(bytes(body).decode("utf-8"))
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise ValueError(f"invalid JSON request: {exc}") from exc
        value = to_json_value(value)
    else:
        value = to_json_value(body)
    if not isinstance(value, dict):
        raise ValueError("invalid request body: expected a JSON object")
    return value


class _ProtocolRequest:
    _request_name = "request"

    def __init__(self, body: Any) -> None:
        self._body = _decode_json_body(body)
        self._consumed = False
        self._validate_header()

    def _validate_header(self) -> None:
        if not isinstance(self._body.get("model"), str):
            raise ValueError("invalid request body: missing field `model`")

    @property
    def model(self) -> str:
        if self._consumed:
            raise RuntimeError("protocol request has been consumed")
        return self._body["model"]

    def _take(self) -> dict[str, Any]:
        if self._consumed:
            raise RuntimeError("protocol request has been consumed")
        self._consumed = True
        return self._body


# --------------------------------------------------------------------------- #
# Chat Completions
# --------------------------------------------------------------------------- #
class ChatCompletionRequest(_ProtocolRequest):
    def _validate_header(self) -> None:
        super()._validate_header()
        messages = self._body.get("messages")
        if not isinstance(messages, list):
            raise ValueError("invalid request body: missing field `messages`")
        for message in messages:
            if not isinstance(message, dict) or not isinstance(message.get("role"), str):
                raise ValueError("invalid request body: invalid message")

    def convert(self, options: ConversionOptions = None) -> ConversationRequest:
        if options is None:
            options = ConversionOptions()
        if not isinstance(options, ConversionOptions):
            raise TypeError("options must be ConversationOptions")
        body = self._take()
        model_version = options.resolve_model_version(body["model"])
        thinking = body.get("thinking")
        thinking_type = thinking.get("type") if isinstance(thinking, dict) else None
        if thinking_type not in (None, "enabled", "adaptive", "disabled"):
            raise ValueError("invalid thinking type")
        effort = body.get("reasoning_effort")
        if effort not in (None, "none", "minimal", "low", "medium", "high",
                          "xhigh", "ultra", "max"):
            raise ValueError("invalid reasoning_effort")
        thinking_mode, reasoning_effort = _resolve_thinking_mode(
            options.default_thinking_mode, thinking_type, effort)
        tools = body.get("tools") or []
        if not isinstance(tools, list):
            raise ValueError("tools must be an array")
        for index, tool in enumerate(tools):
            if not isinstance(tool, dict) or not isinstance(tool.get("function"), dict):
                raise ValueError("invalid tool declaration")
            _validate_tool_name(tool["function"].get("name"), f"tools[{index}].function")
        has_tools = bool(tools)
        messages = body.get("messages") or []
        has_tool_context = has_tools or any(
            (message.get("role") == "assistant" and message.get("tool_calls") is not None)
            or message.get("role") == "tool"
            for message in messages)
        image_token = options.special_tokens.token(SpecialToken.Image)
        converted_messages = self._transform_messages(
            messages, image_token, model_version)
        converted_messages = _normalize_reasoning_content(
            converted_messages, thinking_mode, has_tools,
            options.reasoning_content_behavior,
            "The `reasoning_content` in the thinking mode must be passed back to the API.")
        is_prefix = self._validate_prefix(converted_messages)
        response_format_raw = body.get("response_format")
        json_mode = False
        if isinstance(response_format_raw, dict):
            json_mode = response_format_raw.get("type") == "json_object"
        if json_mode and not _contains_json_instruction(converted_messages):
            raise _err(
                "Prompt must contain the word 'json' in some form to use "
                "'response_format' of type 'json_object'.")
        converted_tools, tool_choice, named_choice = self._convert_tools(
            tools, body.get("tool_choice"), thinking_mode)
        if json_mode and is_prefix:
            raise _err("response_format json_object should not be used with prefix")
        if has_tool_context and is_prefix:
            raise _err("Function call should not be used with prefix")
        self._validate_api_params(body.get("stop"), body.get("stream"),
                                  body.get("stream_options"))
        response_format, constraint_format, has_response_format = self._response_format(
            response_format_raw)
        output_constraint = _resolve_output_constraint(
            converted_tools, tool_choice, constraint_format, has_response_format)
        inference = _RawInference(
            thinking_mode=thinking_mode,
            n=body.get("n"),
            presence_penalty=body.get("presence_penalty"),
            frequency_penalty=body.get("frequency_penalty"),
            temperature=body.get("temperature"),
            top_p=body.get("top_p"),
            logprobs=body.get("logprobs"),
            top_logprobs=body.get("top_logprobs"),
            max_tokens=body.get("max_tokens"),
            clamp_max_tokens=False,
            seed=body.get("seed"),
        ).build(options.resolve_max_tokens_upper_bound(thinking_mode))
        parse_tool_calls = bool(converted_tools) and tool_choice != "none"
        inference = InferenceOptions(
            max_tokens=inference.max_tokens,
            temperature=inference.temperature,
            top_p=model_version.resolve_top_p(
                body.get("top_p"), thinking_mode,
                parse_tool_calls),
            logprobs=inference.logprobs,
            top_logprobs=inference.top_logprobs,
            seed=inference.seed,
            output_constraint=output_constraint,
        )
        stop = body.get("stop")
        if isinstance(stop, str):
            stop_sequences = [stop]
        elif isinstance(stop, list):
            stop_sequences = list(stop)
        else:
            stop_sequences = []
        stream_options = body.get("stream_options")
        stream = body.get("stream") is True
        parsing_options = ParsingOptions(
            parse_tool_calls=parse_tool_calls,
            starts_in_tool_calls=(tool_choice == "required"),
            parse_json_output=json_mode,
            thinking_initial_stage=(_thinking_initial_stage(converted_messages)
                                    if thinking_mode else None),
            stop_sequences=stop_sequences,
            special_tokens=options.special_tokens,
        )
        conversation = Conversation(
            converted_messages,
            thinking_mode=thinking_mode,
            tools=converted_tools,
            tool_choice=tool_choice,
            reasoning_effort=reasoning_effort,
            response_format=("text" if response_format.kind in ("json_schema", "regex")
                             else response_format.kind),
            response_schema=(response_format.schema
                             if response_format.kind == "json_schema" else None),
            response_regex=(response_format.regex
                            if response_format.kind == "regex" else None),
        )
        return ConversationRequest(
            conversation=conversation,
            model_version=model_version,
            inference_options=inference,
            parsing_options=parsing_options,
            stream=stream,
            response_options=ResponseOptions(
                include_usage=bool((stream_options or {}).get("include_usage"))
                if isinstance(stream_options, dict) else False),
        )

    @staticmethod
    def chunk_generator(request: ConversationRequest, response_id: str,
                        model: str) -> ChatCompletionChunkGenerator:
        stage = request.parsing_options.thinking_initial_stage
        starts_in_reasoning = bool(stage is not None and stage.starts_in_reasoning())
        return ChatCompletionChunkGenerator(
            response_id, model,
            include_usage=(not request.stream or request.response_options.include_usage),
            thinking_mode=request.conversation.thinking_mode,
        ).with_starts_in_reasoning(starts_in_reasoning)

    @staticmethod
    def _validate_prefix(messages: list[Message]) -> bool:
        index = next((i for i, message in enumerate(messages)
                      if isinstance(message, AssistantMessage) and message.prefix), None)
        if index is None:
            return False
        if index != len(messages) - 1:
            raise _err(
                "Invalid completion message: prefix set true with message which is "
                "not final message or message role is not assistant")
        return True

    @staticmethod
    def _validate_api_params(stop: Any, stream: Any,
                             stream_options: Any) -> None:
        if isinstance(stop, list):
            for value in stop:
                if not isinstance(value, str):
                    raise ValueError("stop must be a string or list of strings")
            _validate_stop_sequences(stop)
        elif isinstance(stop, str):
            _validate_stop_sequence(stop)
        elif stop is not None:
            raise ValueError("stop must be a string or list of strings")
        if stream is not True and stream_options is not None:
            raise _err("stream_options should be set along with stream = true")

    @staticmethod
    def _response_format(raw: Any) -> tuple[Any, Any, bool]:
        from .core import ResponseFormatSpec
        if raw is None:
            return ResponseFormatSpec("text"), ResponseFormatSpec("text"), False
        if not isinstance(raw, dict):
            raise ValueError("response_format must be an object")
        kind = raw.get("type")
        if kind == "text":
            return ResponseFormatSpec("text"), ResponseFormatSpec("text"), True
        if kind == "json_object":
            return (ResponseFormatSpec("json_object"), ResponseFormatSpec("json_object"),
                    True)
        if kind == "json_schema":
            json_schema = raw.get("json_schema")
            if not isinstance(json_schema, dict) or "schema" not in json_schema:
                raise ValueError("invalid json_schema response format")
            schema = json_schema["schema"]
            normalized = _validate_response_schema(schema, json_schema.get("strict"))
            return (ResponseFormatSpec("json_schema", schema),
                    ResponseFormatSpec("json_schema", normalized), True)
        if kind == "regex":
            regex = raw.get("regex")
            if not isinstance(regex, str):
                raise ValueError("regex response format requires a string")
            return (ResponseFormatSpec("regex", regex=regex),
                    ResponseFormatSpec("regex", regex=regex), True)
        raise ValueError(f"unknown response_format type {kind!r}")

    def _convert_tools(self, tools: list[dict[str, Any]], choice_raw: Any,
                       thinking_mode: bool) -> tuple[list[ToolDefinition], str, str | None]:
        if isinstance(choice_raw, str):
            choice = choice_raw
        elif isinstance(choice_raw, dict):
            choice = "named"
        elif choice_raw is None:
            choice = None
        else:
            raise ValueError("expected one of `none`, `auto`, `required` or a tool")
        if choice == "none":
            return [], "none", None
        if not tools:
            return [], "auto", None
        declarations = []
        for tool in tools:
            function = tool["function"]
            declarations.append(_ToolDeclaration(
                name=function.get("name"),
                description=function.get("description"),
                parameters=function.get("parameters"),
                strict=function.get("strict"),
                defer_loading=False,
            ))
        named = None
        if choice == "named":
            function = choice_raw.get("function") if isinstance(choice_raw, dict) else None
            if isinstance(function, dict) and isinstance(function.get("name"), str):
                named = function["name"]
            else:
                raise ValueError("named tool choice needs a function name")
        converted, resolved = _convert_client_tools(
            declarations, choice, thinking_mode, named=named)
        return converted, resolved, named

    def _content_to_prompt(
            self, content: Any, message_index: int, image_token: str,
            model_version: ModelVersion, *, path_prefix: str = ".messages",
            error_path: str | None = None
    ) -> tuple[Prompt, list[ImageSource]]:
        path = error_path or f"{path_prefix}[{message_index}]"
        if isinstance(content, str):
            return Prompt.plain(content), []
        if not isinstance(content, list):
            raise ValueError("content should be a string or a list")
        contents: list[Prompt] = []
        sources: list[ImageSource] = []
        supports_image = model_version.supports_image()
        for block_index, block in enumerate(content):
            if not isinstance(block, dict):
                raise ValueError("content blocks must be objects")
            block_type = block.get("type")
            if block_type == "text":
                text = block.get("text")
                if not isinstance(text, str):
                    raise ValueError("text block needs a string text")
                contents.append(Prompt.plain(text))
            elif block_type == "image_url":
                if not supports_image:
                    contents.append(Prompt.plain(UNSUPPORTED_IMAGE_PLACEHOLDER))
                    continue
                image_url = block.get("image_url")
                if not isinstance(image_url, dict) or not isinstance(
                        image_url.get("url"), str):
                    raise ValueError("image_url block needs image_url.url")
                url = image_url["url"]
                detail = image_url.get("detail")
                if detail is not None and detail not in (
                        "low", "high", "original", "auto"):
                    raise ValueError(f"invalid detail {detail!r}")
                def too_long(length: int, block_index: int = block_index) -> str:
                    return (
                        f"{path}.image_url.url[{block_index}]: image_url.url external "
                        f"link length {length} too long, max link length "
                        f"{_MAX_IMAGE_URL_LEN}. Consider passing file data directly "
                        "with base64 data url instead.")
                sources.append(_image_url_source(url, detail, path, too_long))
                contents.append(Prompt.special(image_token))
            elif block_type == "file":
                if not supports_image:
                    contents.append(Prompt.plain(UNSUPPORTED_IMAGE_PLACEHOLDER))
                    continue
                file_id = block.get("file_id")
                file_data = block.get("file_data")
                filename = block.get("filename")
                def file_error(detail: str) -> ConversionError:
                    return _err(f"{path}: {detail}")
                if file_id is None and file_data is None:
                    raise file_error("file must have a file_id or file_data")
                if file_id is not None and file_data is not None:
                    raise file_error("file cannot have both file_id and file_data")
                if file_id is not None and filename is not None:
                    raise file_error("file cannot have filename when file_id is present")
                if file_id is not None:
                    raise file_error(
                        "file_id is not supported. Pass the image as a base64 data "
                        "url instead.")
                if not isinstance(file_data, str):
                    raise file_error("file_data must be a string")
                sources.append(_file_data_image_source(file_data, path))
                contents.append(Prompt.special(image_token))
            else:
                raise ValueError(f"unknown content block type {block_type!r}")
        return Prompt.join(contents, "\n\n"), sources

    @staticmethod
    def _strip_billing_header(content: Prompt) -> Prompt:
        text = content.as_str()
        if not text.startswith("x-anthropic-billing-header"):
            return content
        positions = [pos for pos in (text.find("\n"), text.find("You are"))
                     if pos >= 0]
        if not positions:
            return Prompt()
        start = min(positions)
        trimmed = text[start:].lstrip()
        offset = len(text) - len(trimmed)
        return content.split_off(offset)

    def _transform_messages(
            self, messages: list[dict[str, Any]], image_token: str,
            model_version: ModelVersion) -> list[Message]:
        if not messages:
            raise _err("Empty input messages")
        result: list[Message] = []
        index = 0
        while index < len(messages):
            raw = messages[index]
            role = raw.get("role")
            if role in ("system", "user"):
                content, sources = self._content_to_prompt(
                    raw.get("content"), index, image_token, model_version)
                if role == "system":
                    content = self._strip_billing_header(content)
                    if content.is_empty():
                        index += 1
                        continue
                    _validate_data_url_sources(sources, f".messages[{index}]")
                    result.append(SystemMessage._from_prompt(content, sources))
                else:
                    _validate_data_url_sources(sources, f".messages[{index}]")
                    result.append(UserMessage._from_prompt(content, sources))
                index += 1
                continue
            if role == "latest_reminder":
                content = raw.get("content")
                if not isinstance(content, str):
                    raise ValueError("latest_reminder content must be a string")
                result.append(LatestReminderMessage(content))
                index += 1
                continue
            if role == "assistant":
                content_raw = raw.get("content")
                tool_calls_raw = raw.get("tool_calls")
                if content_raw is None and tool_calls_raw is None:
                    raise _err("Invalid assistant message: content or tool_calls must be set")
                content = ""
                if content_raw is not None:
                    prompt, sources = self._content_to_prompt(
                        content_raw, index, image_token, model_version)
                    if sources:
                        raise _err("Image in assistant message is not supported")
                    content = prompt.as_str()
                reasoning = raw.get("reasoning_content")
                if reasoning is not None and not isinstance(reasoning, str):
                    raise ValueError("reasoning_content must be a string")
                prefix = raw.get("prefix") is True
                tool_calls: list[ToolCall] | None = None
                tool_results: list[Message] = []
                if tool_calls_raw is not None:
                    if not isinstance(tool_calls_raw, list):
                        raise ValueError("tool_calls must be a list")
                    if len(tool_calls_raw) == 0:
                        raise _err(
                            f"Invalid 'messages[{index}].tool_calls': empty array. "
                            "Expected an array with minimum length 1, but got an "
                            "empty array instead.")
                    tool_calls = []
                    ids: set[str] = set()
                    for tool_call in tool_calls_raw:
                        if not isinstance(tool_call, dict):
                            raise ValueError("invalid tool_call")
                        call_id = tool_call.get("id")
                        function = tool_call.get("function")
                        if not isinstance(call_id, str) or not isinstance(function, dict):
                            raise ValueError("invalid tool_call")
                        if call_id in ids:
                            raise _err(
                                f"Duplicate value for 'tool_call_id' of {call_id} in "
                                f"message[{index}]")
                        ids.add(call_id)
                        tool_calls.append(ToolCall(
                            call_id, function.get("name"), function.get("arguments")))
                    checked: set[str] = set()
                    for offset in range(len(tool_calls)):
                        tool_index = index + 1 + offset
                        if tool_index >= len(messages):
                            raise _err(
                                "An assistant message with 'tool_calls' must be "
                                "followed by tool messages responding to each "
                                "'tool_call_id'. (insufficient tool messages "
                                "following tool_calls message)")
                        tool_raw = messages[tool_index]
                        if tool_raw.get("role") != "tool":
                            raise _err(
                                "An assistant message with 'tool_calls' must be "
                                "followed by tool messages responding to each "
                                "'tool_call_id'. (insufficient tool messages "
                                "following tool_calls message)")
                        tool_call_id = tool_raw.get("tool_call_id")
                        if not isinstance(tool_call_id, str) or tool_call_id not in ids:
                            raise _err(
                                "An assistant message with 'tool_calls' must be "
                                "followed by tool messages responding to each "
                                "'tool_call_id', The following tool_call_ids did not "
                                f"have response messages: {tool_call_id}")
                        if tool_call_id in checked:
                            raise _err(
                                f"Duplicate value for 'tool_call_id' of "
                                f"{tool_call_id} in message[{tool_index}]")
                        checked.add(tool_call_id)
                        tool_content, tool_sources = self._content_to_prompt(
                            tool_raw.get("content"), tool_index, image_token,
                            model_version)
                        _validate_data_url_sources(
                            tool_sources, f".messages[{tool_index}]")
                        tool_results.append(ToolMessage._from_prompt(
                            tool_content, tool_call_id, tool_sources))
                    index += 1 + len(tool_calls)
                    result.append(AssistantMessage(
                        content, reasoning, tool_calls, prefix))
                    result.extend(tool_results)
                    continue
                result.append(AssistantMessage(content, reasoning, None, prefix))
                index += 1
                continue
            if role == "tool":
                raise _err(
                    "Messages with role 'tool' must be a response to a preceding "
                    "message with 'tool_calls'")
            raise ValueError(f"unknown message role {role!r}")
        return result


# --------------------------------------------------------------------------- #
# Anthropic Messages
# --------------------------------------------------------------------------- #
class MessagesRequest(_ProtocolRequest):
    def _validate_header(self) -> None:
        super()._validate_header()
        messages = self._body.get("messages")
        if not isinstance(messages, list):
            raise ValueError("invalid request body: missing field `messages`")

    def convert(self, options: ConversionOptions = None) -> ConversationRequest:
        if options is None:
            options = ConversionOptions()
        if not isinstance(options, ConversionOptions):
            raise TypeError("options must be ConversionOptions")
        body = self._take()
        model_version = options.resolve_model_version(body["model"])
        thinking = body.get("thinking")
        thinking_type = thinking.get("type") if isinstance(thinking, dict) else None
        output_config = body.get("output_config")
        effort = output_config.get("effort") if isinstance(output_config, dict) else None
        thinking_mode, reasoning_effort = _resolve_thinking_mode(
            options.default_thinking_mode, thinking_type, effort)
        tool_set = self._partition_tools(
            body.get("tools"), options, model_version)
        image_token = options.special_tokens.token(SpecialToken.Image)
        messages = self._transform_messages(
            body["messages"], body.get("system"), image_token, options,
            model_version, tool_set["client_tools"])
        messages = _normalize_reasoning_content(
            messages, thinking_mode, tool_set["has_tools"],
            options.reasoning_content_behavior,
            "The `content[].thinking` in the thinking mode must be passed back to the API.")
        converted_tools, tool_choice, named = self._convert_tools(
            tool_set, body.get("tool_choice"), thinking_mode)
        messages = _normalize_message_tools(messages, converted_tools)
        output_constraint = _resolve_output_constraint(
            converted_tools, tool_choice,
            ("text", None, None), False)
        stop_sequences = body.get("stop_sequences") or []
        if not isinstance(stop_sequences, list):
            raise ValueError("stop_sequences must be a list")
        _validate_stop_sequences(stop_sequences)
        inference = _RawInference(
            thinking_mode=thinking_mode,
            temperature=body.get("temperature"),
            top_p=body.get("top_p"),
            max_tokens=body.get("max_tokens"),
            clamp_max_tokens=True,
        ).build(options.resolve_max_tokens_upper_bound(thinking_mode))
        parse_tool_calls = tool_choice != "none" and bool(converted_tools)
        inference = InferenceOptions(
            max_tokens=inference.max_tokens,
            temperature=inference.temperature,
            top_p=model_version.resolve_top_p(
                body.get("top_p"), thinking_mode, parse_tool_calls),
            logprobs=inference.logprobs,
            top_logprobs=inference.top_logprobs,
            seed=inference.seed,
            output_constraint=output_constraint,
        )
        parsing_options = ParsingOptions(
            parse_tool_calls=parse_tool_calls,
            starts_in_tool_calls=(tool_choice == "required"),
            parse_json_output=False,
            thinking_initial_stage=(ThinkingInitialStage.ReasoningStart
                                    if thinking_mode else None),
            stop_sequences=stop_sequences,
            special_tokens=options.special_tokens,
        )
        conversation = Conversation(
            messages,
            thinking_mode=thinking_mode,
            tools=converted_tools,
            tool_choice=tool_choice,
            reasoning_effort=reasoning_effort,
        )
        return ConversationRequest(
            conversation=conversation,
            model_version=model_version,
            inference_options=inference,
            parsing_options=parsing_options,
            stream=body.get("stream") is True,
        )

    @staticmethod
    def chunk_generator(request: ConversationRequest, response_id: str,
                        model: str) -> MessagesChunkGenerator:
        return MessagesChunkGenerator(
            response_id, model, request.conversation.thinking_mode)

    def _partition_tools(self, tools: Any, options: ConversionOptions,
                         model_version: ModelVersion) -> dict[str, Any]:
        if tools is None:
            tools = []
        if not isinstance(tools, list):
            raise ValueError("tools must be a list")
        client: list[_ToolDeclaration] = []
        dropped_names: set[str] = set()
        for index, tool in enumerate(tools):
            if not isinstance(tool, dict):
                raise ValueError("tool must be an object")
            if "type" in tool:
                tool_type = tool.get("type")
                if (isinstance(tool_type, str) and tool_type.startswith("web_search")
                        and options.messages_web_search is WebSearchBehavior.Drop):
                    dropped_names.add(tool.get("name") or "web_search")
                    continue
                raise _err(f"tools[{index}]: server tools are not supported")
            if "name" not in tool:
                raise ValueError("missing field `name`")
            name = tool["name"]
            _validate_tool_name(name, f"tools[{index}]")
            client.append(_ToolDeclaration(
                name=name,
                description=tool.get("description"),
                parameters=tool.get("input_schema"),
                strict=None,
                defer_loading=(model_version.supports_mid_conversation_system()
                               and tool.get("defer_loading") is True),
            ))
        if client and all(tool.defer_loading for tool in client):
            raise _err(
                "tools: at least one tool must have defer_loading=false. All tools "
                "cannot be deferred.")
        return {
            "client_tools": client,
            "dropped_server_tool_names": dropped_names,
            "has_tools": bool(tools),
        }

    def _convert_tools(self, tool_set: dict[str, Any], choice_raw: Any,
                       thinking_mode: bool) -> tuple[list[ToolDefinition], str, str | None]:
        if isinstance(choice_raw, dict) and choice_raw.get("type") == "none":
            return [], "none", None
        if not tool_set["has_tools"]:
            return [], "auto", None
        named = None
        choice = "auto"
        if isinstance(choice_raw, dict) and choice_raw.get("type") == "tool":
            name = choice_raw.get("name")
            if name in tool_set["dropped_server_tool_names"]:
                choice = "auto"
            else:
                choice = "named"
                named = name
        converted, resolved = _convert_client_tools(
            tool_set["client_tools"], choice, thinking_mode, named=named)
        return converted, resolved, named

    @staticmethod
    def _system_prompt(system: Any) -> Prompt:
        if system is None:
            return Prompt()
        if isinstance(system, str):
            return Prompt.plain(system)
        if isinstance(system, list):
            parts: list[Prompt] = []
            for index, block in enumerate(system):
                if not isinstance(block, dict) or block.get("type") != "text":
                    raise ValueError("system blocks must be text blocks")
                text = block.get("text")
                if not isinstance(text, str):
                    raise ValueError("text block needs text")
                if index == 0 and text.lower().startswith(
                        "x-anthropic-billing-header"):
                    continue
                parts.append(Prompt.plain(text))
            return Prompt.join(parts, "\n\n")
        raise ValueError("system must be a string or a list")

    @staticmethod
    def _plain_block(block: dict[str, Any], path: str, image_token: str,
                     model_version: ModelVersion, image_path: str | None = None
                     ) -> tuple[Prompt, ImageSource | None]:
        block_type = block.get("type")
        if block_type == "text":
            text = block.get("text")
            if not isinstance(text, str):
                raise ValueError("text block needs text")
            return Prompt.plain(text), None
        if block_type == "document":
            source = block.get("source") or {}
            media_type = source.get("media_type") if isinstance(source, dict) else None
            return Prompt.plain(
                f"[Unsupported document type: {media_type or 'unknown'}]"), None
        if block_type == "image":
            if not model_version.supports_image():
                return Prompt.plain(UNSUPPORTED_IMAGE_PLACEHOLDER), None
            source = block.get("source")
            if not isinstance(source, dict):
                raise ValueError("image block needs source")
            source_type = source.get("type")
            if source_type == "base64":
                media_type = source.get("media_type")
                data = source.get("data")
                if media_type not in ("image/jpeg", "image/jpg", "image/png",
                                      "image/gif", "image/webp"):
                    raise _err(f"{path}: {UNSUPPORTED_IMAGE_ERROR_MESSAGE}")
                if not isinstance(data, str):
                    raise ValueError("base64 image needs data")
                image = _base64_image_source(
                    media_type, data, path, image_path or path)
                return Prompt.special(image_token), image
            if source_type == "url":
                url = source.get("url")
                if not isinstance(url, str):
                    raise ValueError("url image needs url")
                image = _external_image_source(url, path, image_path or path)
                return Prompt.special(image_token), image
            if source_type == "file":
                raise _err(
                    f"{path}: file_id is not supported. Pass the image as a base64 "
                    "data url instead.")
            raise ValueError("unknown image source type")
        raise ValueError(f"unexpected content block type {block_type!r}")

    def _tool_result_content(self, content: Any, path: str, image_token: str,
                             model_version: ModelVersion) -> tuple[Prompt, list[ImageSource]]:
        if content is None:
            return Prompt(), []
        if isinstance(content, str):
            return Prompt.plain(content), []
        if not isinstance(content, list):
            raise ValueError("tool_result content must be a string or list")
        parts: list[Prompt] = []
        sources: list[ImageSource] = []
        for index, block in enumerate(content):
            if not isinstance(block, dict):
                raise ValueError("tool_result blocks must be objects")
            if block.get("type") == "tool_reference":
                tool_name = block.get("tool_name")
                if not isinstance(tool_name, str):
                    raise ValueError("tool_reference needs tool_name")
                parts.append(Prompt.plain(tool_name))
                continue
            prompt, source = self._plain_block(
                block, f"{path}.content[{index}]", image_token, model_version, path)
            parts.append(prompt)
            if source is not None:
                sources.append(source)
        return Prompt.join(parts, "\n\n"), sources

    def _transform_messages(
            self, messages: list[Any], system: Any, image_token: str,
            options: ConversionOptions, model_version: ModelVersion,
            tools: list[_ToolDeclaration]) -> list[Message]:
        if not isinstance(messages, list) or not messages:
            raise _err("messages: at least one message is required")
        tool_by_name = {tool.name: tool for tool in tools}
        result: list[Message] = []
        if system is not None:
            result.append(SystemMessage._from_prompt(self._system_prompt(system)))
        pending_tool_use_ids: dict[str, int] = {}

        def ensure_no_pending(_message_index: int) -> None:
            if pending_tool_use_ids:
                ids = ", ".join(pending_tool_use_ids)
                raise _err(
                    f"messages.{_message_index}: `tool_use` ids were found without "
                    f"`tool_result` blocks immediately after: {ids}. Each `tool_use` "
                    "block must have a corresponding `tool_result` block in the next "
                    "message.")

        for message_index, message in enumerate(messages):
            if not isinstance(message, dict):
                raise ValueError("message must be an object")
            role = message.get("role")
            content = message.get("content")
            if role == "user" and isinstance(content, str):
                ensure_no_pending(message_index)
                result.append(UserMessage(content))
                continue
            if role == "assistant" and isinstance(content, str):
                ensure_no_pending(message_index)
                result.append(AssistantMessage(content))
                continue
            if role == "system":
                ensure_no_pending(message_index)
                if isinstance(content, str):
                    prompt = Prompt.plain(content)
                    sources: list[ImageSource] = []
                    added_tools: list[ToolDefinition] = []
                elif isinstance(content, list):
                    parts: list[Prompt] = []
                    sources = []
                    added_tools = []
                    for block_index, block in enumerate(content):
                        if not isinstance(block, dict):
                            raise ValueError("content block must be an object")
                        block_type = block.get("type")
                        if block_type in ("text", "image", "document"):
                            prompt_block, source = self._plain_block(
                                block,
                                f"messages.{message_index}.content[{block_index}]",
                                image_token, model_version,
                                f"messages.{message_index}")
                            parts.append(prompt_block)
                            if source is not None:
                                sources.append(source)
                        elif block_type == "tool_addition":
                            tool_ref = block.get("tool")
                            name = tool_ref.get("name") if isinstance(tool_ref, dict) else None
                            if name not in tool_by_name:
                                raise _err(
                                    f"messages.{message_index}.content[{block_index}]: "
                                    f"`tool_addition` references unknown tool '{name}'")
                            declaration = tool_by_name[name]
                            added_tools.append(ToolDefinition(
                                declaration.name, declaration.description,
                                _normalize_tool_parameters(
                                    declaration.name, declaration.parameters, None),
                                None, declaration.defer_loading))
                        elif block_type in ("thinking",):
                            raise _err(
                                f"messages.{message_index}.content: thinking blocks may "
                                "only be in `assistant` messages")
                        elif block_type in ("tool_use", "server_tool_use"):
                            raise _err(
                                f"messages.{message_index}: `tool_use` blocks can only "
                                "be in `assistant` messages")
                        elif block_type == "tool_result":
                            raise _err(
                                f"messages.{message_index}: `tool_result` blocks can "
                                "only be in `user` messages")
                        elif block_type == "web_search_tool_result":
                            raise _err(
                                f"messages.{message_index}: `web_search_tool_result` "
                                "blocks can only be in `assistant` messages")
                        else:
                            raise ValueError(f"unknown content block type {block_type!r}")
                    prompt = Prompt.join(parts, "\n\n")
                else:
                    raise ValueError("content should be a string or a list")
                if model_version.supports_mid_conversation_system():
                    result.append(SystemMessage._from_prompt(
                        prompt, sources, added_tools if added_tools else None))
                elif not prompt.is_empty():
                    wrapped = Prompt.plain("<system-reminder>\n")
                    wrapped += prompt
                    wrapped.push_plain("\n</system-reminder>")
                    result.append(UserMessage._from_prompt(wrapped, sources))
                continue
            if role == "user" and isinstance(content, list):
                if not content:
                    raise _err(
                        f"messages.{message_index}: all messages must have non-empty "
                        "content")
                matched: set[str] = set()
                referenced_tools: list[ToolDefinition] = []
                for block_index, block in enumerate(content):
                    path = f"messages.{message_index}.content[{block_index}]"
                    if not isinstance(block, dict):
                        raise ValueError("content block must be an object")
                    block_type = block.get("type")
                    if block_type in ("text", "image", "document"):
                        ensure_no_pending(message_index)
                        prompt, source = self._plain_block(
                            block, path, image_token, model_version, path)
                        result.append(UserMessage._from_prompt(
                            prompt, [source] if source else []))
                    elif block_type in ("tool_use", "server_tool_use"):
                        raise _err(
                            f"messages.{message_index}: `tool_use` blocks can only be "
                            "in `assistant` messages")
                    elif block_type == "tool_result":
                        tool_use_id = block.get("tool_use_id")
                        if not isinstance(tool_use_id, str):
                            raise ValueError("tool_result needs tool_use_id")
                        if tool_use_id in matched:
                            raise _err(
                                f"{path}: each tool_use must have a single result. "
                                f"Found multiple `tool_result` blocks with id: "
                                f"{tool_use_id}")
                        if tool_use_id not in pending_tool_use_ids:
                            raise _err(
                                f"unexpected `{path}: tool_use_id` found in "
                                f"`tool_result` blocks: {tool_use_id}. Each "
                                "`tool_result` block must have a corresponding "
                                "`tool_use` block in the previous message.")
                        pending_tool_use_ids.pop(tool_use_id, None)
                        matched.add(tool_use_id)
                        raw_content = block.get("content")
                        if isinstance(raw_content, list):
                            for ref in raw_content:
                                if isinstance(ref, dict) and ref.get("type") == "tool_reference":
                                    name = ref.get("tool_name")
                                    if name not in tool_by_name:
                                        raise _err(
                                            f"{path}: tool reference '{name}' not "
                                            "found in available tools")
                                    declaration = tool_by_name[name]
                                    referenced_tools.append(ToolDefinition(
                                        declaration.name, declaration.description,
                                        _normalize_tool_parameters(
                                            declaration.name, declaration.parameters, None),
                                        None, declaration.defer_loading))
                        prompt, sources = self._tool_result_content(
                            raw_content, f"{path}.tool_result", image_token, model_version)
                        result.append(ToolMessage._from_prompt(
                            prompt, tool_use_id, sources))
                    elif block_type == "tool_addition":
                        raise _err(
                            f"messages.{message_index}: `tool_addition` blocks can "
                            "only be in `system` messages")
                    elif block_type == "thinking":
                        raise _err(
                            f"messages.{message_index}.content: thinking blocks may "
                            "only be in `assistant` messages")
                    elif block_type == "web_search_tool_result":
                        raise _err(
                            f"messages.{message_index}: `web_search_tool_result` "
                            "blocks can only be in `assistant` messages")
                    else:
                        raise ValueError(f"unknown content block type {block_type!r}")
                if pending_tool_use_ids:
                    ids = ", ".join(pending_tool_use_ids)
                    raise _err(
                        f"messages.{message_index - 1}:`tool_use` ids were found "
                        f"without `tool_result` blocks immediately after: {ids}. Each "
                        "`tool_use` block must have a corresponding `tool_result` "
                        "block in the next message.")
                if model_version.supports_mid_conversation_system() and referenced_tools:
                    result.append(SystemMessage._from_prompt(Prompt(),(), referenced_tools))
                continue
            if role == "assistant" and isinstance(content, list):
                ensure_no_pending(message_index)
                if not content:
                    raise _err(
                        f"messages.{message_index}: all messages must have non-empty "
                        "content")
                texts: list[str] = []
                reasoning_parts: list[str] = []
                tool_calls: list[ToolCall] | None = None
                for block_index, block in enumerate(content):
                    path = f"messages.{message_index}.content[{block_index}]"
                    if not isinstance(block, dict):
                        raise ValueError("content block must be an object")
                    block_type = block.get("type")
                    if block_type in ("text", "image", "document"):
                        if tool_calls is not None:
                            ids = ", ".join(pending_tool_use_ids)
                            raise _err(
                                f"messages.{message_index}.{block_index}: `tool_use` "
                                "ids were found without `tool_result` blocks "
                                f"immediately after: {ids}. Each `tool_use` block must "
                                "have a corresponding `tool_result` block in the next "
                                "message.")
                        prompt, source = self._plain_block(
                            block, path, image_token, model_version, path)
                        if source is not None:
                            raise _err("Image in assistant message is unsupported")
                        texts.append(prompt.as_str())
                    elif block_type == "tool_use":
                        call_id = block.get("id")
                        name = block.get("name")
                        if not isinstance(call_id, str) or not isinstance(name, str):
                            raise ValueError("tool_use needs id and name")
                        inp = block.get("input", {})
                        if tool_calls is None:
                            tool_calls = []
                        tool_calls.append(ToolCall(call_id, name, stringify_spaced(inp)))
                        if call_id in pending_tool_use_ids:
                            raise _err(
                                f"{path}: `tool_use` ids must be unique")
                        pending_tool_use_ids[call_id] = block_index
                    elif block_type == "tool_result":
                        raise _err(
                            f"messages.{message_index}: `tool_result` blocks can only "
                            "be in `user` messages")
                    elif block_type == "tool_addition":
                        raise _err(
                            f"messages.{message_index}: `tool_addition` blocks can "
                            "only be in `system` messages")
                    elif block_type == "thinking":
                        thinking = block.get("thinking")
                        if not isinstance(thinking, str):
                            raise ValueError("thinking block needs thinking")
                        reasoning_parts.append(thinking)
                    elif block_type in ("server_tool_use", "web_search_tool_result"):
                        if options.messages_web_search is WebSearchBehavior.Reject:
                            raise _err(
                                "Unsupported content block: server tools are not "
                                "supported")
                    else:
                        raise ValueError(f"unknown content block type {block_type!r}")
                result.append(AssistantMessage(
                    "\n\n".join(texts),
                    "\n\n".join(reasoning_parts) if reasoning_parts else None,
                    tool_calls, False))
                continue
            raise ValueError(f"unknown message role {role!r}")
        if pending_tool_use_ids:
            ids = ", ".join(pending_tool_use_ids)
            raise _err(
                f"messages.{len(messages) - 1}:`tool_use` ids were found without "
                f"`tool_result` blocks immediately after: {ids}. Each `tool_use` "
                "block must have a corresponding `tool_result` block in the next "
                "message.")
        return result


def _tool_search_output_content(tools: Any) -> str:
    """Serialize discovered tools as compact JSON, flattening namespaces."""
    if not isinstance(tools, list):
        tools = []
    flat: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        if tool.get("type") == "namespace":
            namespace = {"name": tool.get("name"),
                         "description": tool.get("description") or ""}
            for inner in tool.get("tools") or []:
                if isinstance(inner, dict):
                    row = dict(inner)
                    row["namespace"] = namespace
                    flat.append(row)
        else:
            flat.append(tool)
    def normalize(row: dict[str, Any]) -> dict[str, Any]:
        kind = row.get("type")
        if kind == "function":
            return {
                "type": "function",
                "name": row.get("name"),
                "description": row.get("description"),
                "parameters": row.get("parameters"),
                "strict": row.get("strict"),
                **({"namespace": row["namespace"]} if "namespace" in row else {}),
            }
        if kind == "custom":
            return {"type": "custom", "name": row.get("name")}
        if kind in ("web_search", "web_search_2025_08_26"):
            return {
                "type": kind,
                "search_context_size": row.get("search_context_size"),
                "user_location": row.get("user_location"),
            }
        if kind == "tool_search":
            return {
                "type": "tool_search",
                "execution": row.get("execution"),
                "description": row.get("description"),
                "parameters": row.get("parameters"),
            }
        if kind == "namespace":
            return {
                "type": "namespace",
                "name": row.get("name"),
                "description": row.get("description"),
                "tools": [normalize(inner) for inner in row.get("tools") or []
                          if isinstance(inner, dict)],
            }
        return to_json_value(row)
    normalized = [normalize(row) for row in flat]
    return json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))


# --------------------------------------------------------------------------- #
# OpenAI Responses
# --------------------------------------------------------------------------- #
class ResponsesRequest(_ProtocolRequest):
    def _validate_header(self) -> None:
        super()._validate_header()
        if "input" in self._body and self._body["input"] is not None:
            if not isinstance(self._body["input"], (str, list)):
                raise ValueError("input should be a string or a list of input items")

    def _echo(self, body: Mapping[str, Any]) -> ResponsesEcho:
        reasoning = dict(body.get("reasoning") or {}) if isinstance(
            body.get("reasoning"), dict) else {}
        if reasoning.get("summary") is None and "generate_summary" in reasoning:
            reasoning["summary"] = reasoning.get("generate_summary")
        reasoning.pop("generate_summary", None)
        reasoning.setdefault("effort", None)
        reasoning.setdefault("summary", None)
        tools = self._echo_tools(body.get("tools"))
        raw_text = body.get("text")
        if isinstance(raw_text, dict):
            text = dict(raw_text)
            if not isinstance(text.get("format"), dict):
                text["format"] = {"type": "text"}
            text.setdefault("verbosity", None)
        else:
            text = {"format": {"type": "text"}, "verbosity": None}
        return ResponsesEcho(
            instructions=body.get("instructions"),
            max_output_tokens=body.get("max_output_tokens"),
            reasoning=reasoning,
            temperature=(body.get("temperature") if body.get("temperature") is not None
                         else 1.0),
            text=text,
            tool_choice=(body.get("tool_choice") if body.get("tool_choice") is not None
                         else "auto"),
            tools=tools,
            top_logprobs=body.get("top_logprobs") or 0,
            top_p=(body.get("top_p") if body.get("top_p") is not None else 1.0),
            user=body.get("user"),
        )

    @staticmethod
    def _echo_tools(raw_tools: Any) -> list[Any]:
        if not isinstance(raw_tools, list):
            return []
        result = []
        for tool in raw_tools:
            if not isinstance(tool, dict):
                continue
            tool_type = tool.get("type")
            if tool_type == "function":
                result.append({
                    "type": "function",
                    "name": tool.get("name"),
                    "description": tool.get("description"),
                    "parameters": tool.get("parameters"),
                    "strict": tool.get("strict"),
                })
            elif tool_type in ("web_search", "web_search_2025_08_26"):
                result.append(tool)
            elif tool_type in ("namespace", "custom", "tool_search"):
                result.append(tool)
        return result

    def echo(self) -> ResponsesEcho:
        if self._consumed:
            raise RuntimeError("protocol request has been consumed")
        return self._echo(self._body)

    def namespace_tool_map(self, options: ConversionOptions) -> dict[str, tuple[str, str]]:
        if self._consumed:
            raise RuntimeError("protocol request has been consumed")
        model_version = options.resolve_model_version(self._body["model"])
        tool_set = self._tool_set(self._body.get("tools"), options, model_version, None)
        return tool_set["namespace_tool_map"]

    def _tool_set(self, raw_tools: Any, options: ConversionOptions,
                  model_version: ModelVersion,
                  input_items: list[Any] | None) -> dict[str, Any]:
        if raw_tools is None:
            raw_tools = []
        if not isinstance(raw_tools, list):
            raise ValueError("tools must be a list")
        groups: list[tuple[int | None, list[Any]]] = [(None, raw_tools)]
        if model_version.supports_mid_conversation_system() and isinstance(input_items, list):
            for index, item in enumerate(input_items):
                if (isinstance(item, dict) and item.get("type") == "tool_search_output"
                        and isinstance(item.get("tools"), list)):
                    groups.append((index, item["tools"]))
        client_tools: list[_ToolDeclaration] = []
        namespace_tools: list[tuple[str, tuple[str, str]]] = []
        discovered_tools: dict[int, list[ToolDefinition]] = {}
        custom_tool_names: set[str] = set()
        client_tool_search = False
        top_level_names = {
            tool.get("name") for _, group in groups for tool in group
            if isinstance(tool, dict) and tool.get("type") == "function"
            and isinstance(tool.get("name"), str)
        }

        def is_name_taken(candidate: str) -> bool:
            return (candidate in top_level_names
                    or any(name == candidate for name, _ in namespace_tools))

        def unique_name(base: str) -> str:
            if not is_name_taken(base):
                return base
            index = 1
            while True:
                candidate = f"{base}_{index}"
                if not is_name_taken(candidate):
                    return candidate
                index += 1

        for item_index, group in groups:
            start = len(client_tools)
            for index, tool in enumerate(group):
                if not isinstance(tool, dict):
                    raise ValueError("tool must be an object")
                path = (f"tools[{index}]" if item_index is None
                        else f"input[{item_index}].tools[{index}]")
                tool_type = tool.get("type")
                if tool_type == "function":
                    name = tool.get("name")
                    _validate_tool_name(name, path)
                    client_tools.append(_ToolDeclaration(
                        name=name, description=tool.get("description"),
                        parameters=tool.get("parameters"),
                        strict=tool.get("strict"), defer_loading=False))
                elif tool_type == "namespace":
                    namespace = tool.get("name")
                    _validate_tool_name(namespace, path)
                    inner_names: set[str] = set()
                    namespace_description = tool.get("description")
                    inner_tools = tool.get("tools") or []
                    if not isinstance(inner_tools, list):
                        raise ValueError("namespace tools must be a list")
                    for inner_index, inner in enumerate(inner_tools):
                        if not isinstance(inner, dict):
                            raise ValueError("namespace tool must be an object")
                        if inner.get("type") == "custom":
                            custom_name = inner.get("name")
                            raise _err(
                                "Currently custom tools are not allowed inside a "
                                f"namespace. Found custom tool '{custom_name}' in "
                                f"{path}.tools[{inner_index}].")
                        if inner.get("type") != "function":
                            continue
                        local_name = inner.get("name")
                        _validate_tool_name(local_name,
                                            f"{path}.tools[{inner_index}]")
                        if local_name in inner_names:
                            raise _err("Tool names within a namespace must be unique.")
                        inner_names.add(local_name)
                        description = inner.get("description")
                        if (model_version is ModelVersion.DeepseekV41Flash
                                and isinstance(namespace_description, str)
                                and namespace_description):
                            description = f"{namespace_description}\n{description or ''}"
                        if model_version is ModelVersion.DeepseekV41Flash:
                            base = f"{namespace}::{local_name}"
                        elif namespace.endswith("_") or local_name.startswith("_"):
                            base = f"{namespace}{local_name}"
                        else:
                            base = f"{namespace}__{local_name}"
                        function_name = unique_name(base)
                        namespace_tools.append(
                            (function_name, (namespace, local_name)))
                        client_tools.append(_ToolDeclaration(
                            name=function_name, description=description,
                            parameters=inner.get("parameters"),
                            strict=inner.get("strict"), defer_loading=False))
                elif tool_type == "custom":
                    custom_name = tool.get("name")
                    if custom_name != "apply_patch":
                        raise _err(
                            f"Unsupported custom tool: '{custom_name}'. Only "
                            "'apply_patch' is supported.")
                    custom_tool_names.add(custom_name)
                    description = _APPLY_PATCH_DESCRIPTION
                    if model_version is ModelVersion.DeepseekV4Pro:
                        description = description.replace(
                            "envelope:\n\n*** Begin Patch",
                            "envelope:\n*** Begin Patch", 1)
                    client_tools.append(_ToolDeclaration(
                        name="apply_patch",
                        description=description,
                        parameters={
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "input": {
                                    "type": "string",
                                    "description": (
                                        "The entire contents of the apply_patch "
                                        "command (the *** Begin Patch ... *** End "
                                        "Patch envelope)."),
                                }
                            },
                            "required": ["input"],
                        },
                        strict=None, defer_loading=False))
                elif tool_type == "tool_search":
                    client_search = tool.get("execution") == "client"
                    client_tool_search |= (item_index is None and client_search)
                    if model_version.supports_mid_conversation_system() and client_search:
                        client_tools.append(_ToolDeclaration(
                            name="tool_search", description=tool.get("description"),
                            parameters=tool.get("parameters"), strict=None,
                            defer_loading=False))
                elif tool_type in ("web_search", "web_search_2025_08_26"):
                    if options.responses_web_search is WebSearchBehavior.Reject:
                        raise _err("Server tools are not supported")
                else:
                    continue
            if item_index is not None:
                found = []
                for declaration in client_tools[start:]:
                    declaration.defer_loading = True
                    found.append(ToolDefinition(
                        declaration.name, declaration.description,
                        _normalize_tool_parameters(
                            declaration.name, declaration.parameters,
                            declaration.strict),
                        declaration.strict, True))
                discovered_tools[item_index] = found
        return {
            "client_tools": client_tools,
            "namespace_tools": namespace_tools,
            "namespace_tool_map": {name: pair for name, pair in namespace_tools},
            "discovered_tools": discovered_tools,
            "custom_tool_names": custom_tool_names,
            "client_tool_search": client_tool_search,
            "has_tools": bool(client_tools),
        }

    def convert(self, options: ConversionOptions = None) -> ConversationRequest:
        if options is None:
            options = ConversionOptions()
        if not isinstance(options, ConversionOptions):
            raise TypeError("options must be ConversionOptions")
        body = self._take()
        model_version = options.resolve_model_version(body["model"])
        reasoning = body.get("reasoning")
        effort = reasoning.get("effort") if isinstance(reasoning, dict) else None
        thinking_mode, reasoning_effort = _resolve_thinking_mode(
            options.default_thinking_mode, None, effort)
        echo = self._echo(body)
        input_value = body.get("input")
        input_items = input_value if isinstance(input_value, list) else None
        tool_set = self._tool_set(
            body.get("tools"), options, model_version, input_items)
        image_token = options.special_tokens.token(SpecialToken.Image)
        messages: list[Message] = []
        instructions = body.get("instructions")
        if isinstance(instructions, str):
            if instructions:
                messages.append(SystemMessage(instructions))
        elif instructions is not None:
            raise ValueError("instructions must be a string")
        if input_value is None:
            if not messages:
                raise _err("Either input or instructions must be provided")
        elif isinstance(input_value, str):
            messages.append(UserMessage(input_value))
        else:
            messages.extend(self._transform_items(
                input_value, tool_set, image_token, model_version))
        messages = _normalize_reasoning_content(
            messages, thinking_mode, tool_set["has_tools"],
            options.reasoning_content_behavior,
            "The `reasoning_text` in the thinking mode must be passed back to the API.")
        converted_tools, tool_choice, named = self._convert_tools(
            tool_set, body.get("tool_choice"), thinking_mode, options)
        messages = _normalize_message_tools(messages, converted_tools)
        response_format, constraint_format = self._text_format(
            body.get("text"), messages)
        output_constraint = _resolve_output_constraint(
            converted_tools, tool_choice, constraint_format,
            response_format[0] != "text")
        inference = _RawInference(
            thinking_mode=thinking_mode,
            temperature=body.get("temperature"),
            top_p=body.get("top_p"),
            logprobs=True if body.get("top_logprobs") is not None else None,
            top_logprobs=body.get("top_logprobs"),
            max_tokens=body.get("max_output_tokens"),
            clamp_max_tokens=False,
        ).build(options.resolve_max_tokens_upper_bound(thinking_mode))
        parse_tool_calls = bool(converted_tools) and tool_choice != "none"
        inference = InferenceOptions(
            max_tokens=inference.max_tokens,
            temperature=inference.temperature,
            top_p=model_version.resolve_top_p(
                body.get("top_p"), thinking_mode, parse_tool_calls),
            logprobs=inference.logprobs,
            top_logprobs=inference.top_logprobs,
            seed=inference.seed,
            output_constraint=output_constraint,
        )
        parsing_options = ParsingOptions(
            parse_tool_calls=parse_tool_calls,
            starts_in_tool_calls=(tool_choice == "required"),
            parse_json_output=(response_format[0] == "json_object"),
            thinking_initial_stage=(ThinkingInitialStage.ReasoningStart
                                    if thinking_mode else None),
            special_tokens=options.special_tokens,
        )
        conversation = Conversation(
            messages,
            thinking_mode=thinking_mode,
            tools=converted_tools,
            tool_choice=tool_choice,
            reasoning_effort=reasoning_effort,
            response_format=("text" if response_format[0] == "json_schema"
                             else response_format[0]),
            response_schema=(response_format[1] if response_format[0] == "json_schema"
                             else None),
        )
        return ConversationRequest(
            conversation=conversation,
            model_version=model_version,
            inference_options=inference,
            parsing_options=parsing_options,
            stream=body.get("stream") is True,
            response_options=ResponseOptions(
                custom_tool_names=set(tool_set["custom_tool_names"]),
                client_tool_search=tool_set["client_tool_search"],
                namespace_tool_map=dict(tool_set["namespace_tool_map"]),
                responses_echo=echo,
            ),
        )

    @staticmethod
    def chunk_generator(request: ConversationRequest, response_id: str,
                        model: str) -> ResponsesChunkGenerator:
        response_options = request.response_options
        generator = ResponsesChunkGenerator(
            response_id, model, request.conversation.thinking_mode,
            echo=response_options.responses_echo,
            namespace_tool_map=response_options.namespace_tool_map,
            custom_tool_names=response_options.custom_tool_names,
            client_tool_search=response_options.client_tool_search,
        )
        return generator

    def _convert_tools(self, tool_set: dict[str, Any], choice_raw: Any,
                       thinking_mode: bool, options: ConversionOptions
                       ) -> tuple[list[ToolDefinition], str, str | None]:
        choice = choice_raw if choice_raw is not None else "auto"
        named = None
        if isinstance(choice, dict):
            value_type = choice.get("type")
            if value_type in ("web_search", "web_search_2025_08_26"):
                if options.responses_web_search is WebSearchBehavior.Reject:
                    raise _err("Server tools are not supported")
                choice = "auto"
            elif value_type in ("function", "custom"):
                choice = "named"
                named = choice.get("name")
            else:
                choice = "auto"
        if choice == "none":
            return [], "none", None
        if not tool_set["client_tools"]:
            return [], "auto", None
        if choice == "named":
            for declaration in tool_set["client_tools"]:
                # Namespace names are mapped to flattened function names; a
                # named namespace tool lookup uses the flattened mapping.
                pass
            if named not in [tool.name for tool in tool_set["client_tools"]]:
                # Try a namespace pair (namespace::local or namespace__local).
                mapped = None
                for function_name, (namespace, local) in tool_set["namespace_tools"]:
                    if named == f"{namespace}::{local}" or named == f"{namespace}__{local}":
                        mapped = function_name
                        break
                if mapped is not None:
                    named = mapped
        converted, resolved = _convert_client_tools(
            tool_set["client_tools"], choice, thinking_mode, named=named)
        return converted, resolved, named

    @staticmethod
    def _text_format(raw: Any, messages: list[Message]) -> tuple[tuple, tuple]:
        if raw is None:
            return ("text", None, None), ("text", None, None)
        if not isinstance(raw, dict):
            raise ValueError("text must be an object")
        fmt = raw.get("format")
        if fmt is None:
            return ("text", None, None), ("text", None, None)
        if not isinstance(fmt, dict):
            raise ValueError("text.format must be an object")
        kind = fmt.get("type")
        if kind == "text":
            return ("text", None, None), ("text", None, None)
        if kind == "json_object":
            if not _contains_json_instruction(messages):
                raise _err(
                    "Response input messages must contain the word 'json' in some "
                    "form to use 'text.format' of type 'json_object'.")
            return ("json_object", None, None), ("json_object", None, None)
        if kind == "json_schema":
            schema = fmt.get("schema")
            normalized = _validate_response_schema(schema, fmt.get("strict"))
            return ("json_schema", schema, None), ("json_schema", normalized, None)
        raise ValueError(f"unknown text.format type {kind!r}")

    def _image_content(self, blocks: list[Any], item_path: str,
                       image_token: str, model_version: ModelVersion
                       ) -> tuple[Prompt, list[ImageSource]]:
        parts: list[Prompt] = []
        sources: list[ImageSource] = []
        for index, block in enumerate(blocks):
            if not isinstance(block, dict):
                raise ValueError("content block must be an object")
            block_type = block.get("type")
            if block_type in ("input_text", "output_text"):
                text = block.get("text")
                if not isinstance(text, str):
                    raise ValueError("text block needs text")
                parts.append(Prompt.plain(text))
            elif block_type == "input_file":
                parts.append(Prompt.plain(UNSUPPORTED_DOCUMENT_PLACEHOLDER))
            elif block_type == "input_image":
                if not model_version.supports_image():
                    parts.append(Prompt.plain(UNSUPPORTED_IMAGE_PLACEHOLDER))
                    continue
                path = f"{item_path}.content[{index}]"
                image_url = block.get("image_url")
                if image_url == "":
                    image_url = None
                file_id = block.get("file_id")
                if image_url is None and file_id is None:
                    raise _err(f"{path}: input_image must have image_url or file_id")
                if image_url is not None and file_id is not None:
                    raise _err(f"{path}: input_image cannot have both image_url and file_id")
                if image_url is None:
                    raise _err(
                        f"{path}: file_id is not supported. Pass the image as a "
                        "base64 data url instead.")
                detail = block.get("detail")
                if detail is not None and detail not in (
                        "low", "high", "original", "auto"):
                    raise ValueError(f"invalid detail {detail!r}")
                def too_long(length: int, path: str = path) -> str:
                    return (
                        f"{path}: image_url external link length {length} too long, "
                        f"max link length {_MAX_IMAGE_URL_LEN}. Consider passing file "
                        "data directly with base64 data url instead.")
                sources.append(_image_url_source(
                    image_url, detail, item_path, too_long))
                parts.append(Prompt.special(image_token))
            else:
                raise ValueError(f"unknown content block type {block_type!r}")
        return Prompt.join(parts, "\n\n"), sources

    def _message_content(self, content: Any, item_path: str, image_token: str,
                         model_version: ModelVersion
                         ) -> tuple[Prompt, list[ImageSource]]:
        if isinstance(content, str):
            return Prompt.plain(content), []
        if isinstance(content, list):
            return self._image_content(content, item_path, image_token, model_version)
        raise ValueError("content should be a string or a list of content blocks")

    def _transform_items(self, items: list[Any], tool_set: dict[str, Any],
                         image_token: str, model_version: ModelVersion) -> list[Message]:
        if not items:
            raise _err("Input items array must not be empty")
        messages: list[Message] = []
        pending_call_ids: set[str] = set()
        resolved_call_ids: set[str] = set()
        pending_calls: list[ToolCall] = []
        pending_outputs: dict[str, list[Message]] = {}
        historical_names: dict[tuple[str, str], str] = {}

        def ensure_no_pending() -> None:
            if pending_call_ids:
                call_id = sorted(pending_call_ids)[0]
                raise _err(f"No tool output found for tool call {call_id}.")

        def flush_group() -> None:
            nonlocal pending_calls, pending_outputs
            if not pending_calls:
                return
            calls = sorted(pending_calls, key=lambda call: call.id)
            results: list[Message] = []
            for call in calls:
                results.extend(pending_outputs.pop(call.id, []))
            if messages and isinstance(messages[-1], AssistantMessage):
                last = messages[-1]
                existing = last.tool_calls or []
                messages[-1] = AssistantMessage(
                    last.content, last.reasoning_content, existing + calls,
                    last.prefix)
            else:
                messages.append(AssistantMessage("", None, calls))
            messages.extend(results)
            pending_calls = []

        def validate_new_call_id(call_id: Any) -> str:
            if not isinstance(call_id, str) or call_id == "":
                raise _err(
                    "Invalid 'input[].call_id': empty string. Expected a string with "
                    "minimum length 1, but got an empty string instead.")
            if call_id in pending_call_ids or call_id in resolved_call_ids:
                raise _err(f"Duplicate 'call_id': {call_id}.")
            pending_call_ids.add(call_id)
            return call_id

        def mark_resolved(call_id: Any) -> str:
            if not isinstance(call_id, str) or call_id == "":
                raise _err(
                    "Invalid 'input[].call_id': empty string. Expected a string with "
                    "minimum length 1, but got an empty string instead.")
            if call_id not in pending_call_ids:
                if call_id in resolved_call_ids:
                    raise _err(f"Duplicate tool output for call_id: {call_id}.")
                raise _err(f"No tool call found for tool output with call_id {call_id}.")
            pending_call_ids.remove(call_id)
            resolved_call_ids.add(call_id)
            return call_id

        def push_message(msg: dict[str, Any], index: int) -> None:
            item_path = f"input[{index}]"
            role = msg.get("role")
            content = msg.get("content")
            if role == "developer" and not model_version.supports_mid_conversation_system():
                role = "user"
            if role in ("system", "developer"):
                prompt, sources = self._message_content(
                    content, item_path, image_token, model_version)
                _validate_data_url_sources(sources, item_path)
                messages.append(SystemMessage._from_prompt(prompt, sources))
            elif role == "user":
                prompt, sources = self._message_content(
                    content, item_path, image_token, model_version)
                _validate_data_url_sources(sources, item_path)
                messages.append(UserMessage._from_prompt(prompt, sources))
            elif role == "assistant":
                prompt, sources = self._message_content(
                    content, item_path, image_token, model_version)
                if sources:
                    raise _err(f"{item_path}: Image in assistant message is unsupported")
                if (messages and isinstance(messages[-1], AssistantMessage)
                        and messages[-1].tool_calls is None):
                    last = messages[-1]
                    text = last.content
                    if prompt.as_str():
                        if text:
                            text += "\n\n"
                        text += prompt.as_str()
                    messages[-1] = AssistantMessage(
                        text, last.reasoning_content, None, last.prefix)
                else:
                    messages.append(AssistantMessage(prompt.as_str()))
            else:
                raise ValueError(f"unknown message role {role!r}")

        def push_tool_output(call_id: str, output: list[Message]) -> None:
            nonlocal pending_outputs
            if pending_calls:
                pending_outputs[call_id] = output
                if len(pending_outputs) >= len(pending_calls):
                    flush_group()
            else:
                messages.extend(output)

        def output_messages(content: Any, item_path: str) -> list[Message]:
            if isinstance(content, list):
                parts: list[Prompt] = []
                sources: list[ImageSource] = []
                for index, block in enumerate(content):
                    if not isinstance(block, dict):
                        raise ValueError("output content block must be an object")
                    block_type = block.get("type")
                    if block_type == "input_text":
                        text = block.get("text")
                        if not isinstance(text, str):
                            raise ValueError("text block needs text")
                        parts.append(Prompt.plain(text))
                    elif block_type == "input_file":
                        parts.append(Prompt.plain(UNSUPPORTED_DOCUMENT_PLACEHOLDER))
                    elif block_type == "input_image":
                        prompt, image_sources = self._image_content(
                            [block], item_path, image_token, model_version)
                        parts.append(prompt)
                        sources.extend(image_sources)
                    else:
                        raise ValueError(f"unknown output content type {block_type!r}")
                _validate_data_url_sources(sources, item_path)
                return [ToolMessage._from_prompt(
                    Prompt.join(parts, "\n\n"), None, sources)]
            if isinstance(content, str):
                return [ToolMessage(content)]
            raise ValueError("output should be a string or a list")

        for item_index, item in enumerate(items):
            if not isinstance(item, dict):
                raise ValueError("invalid input item")
            item_type = item.get("type")
            if item_type in ("function_call", "function_call_output",
                             "reasoning", "custom_tool_call",
                             "custom_tool_call_output", "tool_search_call",
                             "tool_search_output", "web_search_call"):
                if item_type == "function_call":
                    call_id = validate_new_call_id(item.get("call_id"))
                    name = item.get("name")
                    arguments = item.get("arguments")
                    if not isinstance(name, str) or not isinstance(arguments, str):
                        raise ValueError("function_call needs name and arguments")
                    namespace = item.get("namespace")
                    if isinstance(namespace, str):
                        key = (namespace, name)
                        registered = None
                        for function_name, pair in tool_set["namespace_tools"]:
                            if pair == key:
                                registered = function_name
                                break
                        if registered is not None:
                            name = registered
                        elif key in historical_names:
                            name = historical_names[key]
                        else:
                            base = (f"{namespace}::{name}"
                                    if model_version is ModelVersion.DeepseekV41Flash
                                    else (f"{namespace}{name}"
                                          if namespace.endswith("_") or name.startswith("_")
                                          else f"{namespace}__{name}"))
                            candidate = base
                            suffix = 1
                            existing = {d.name for d in tool_set["client_tools"]}
                            while candidate in existing or candidate in historical_names.values():
                                candidate = f"{base}_{suffix}"
                                suffix += 1
                            historical_names[key] = candidate
                            name = candidate
                    pending_calls.append(ToolCall(call_id, name, arguments))
                elif item_type == "function_call_output":
                    item_path = f"input[{item_index}]"
                    output = output_messages(item.get("output"), item_path)
                    call_id_raw = item.get("call_id")
                    if call_id_raw is None:
                        ensure_no_pending()
                        flush_group()
                        messages.extend(output)
                    else:
                        call_id = mark_resolved(call_id_raw)
                        for message in output:
                            if isinstance(message, ToolMessage):
                                messages_copy = ToolMessage._from_prompt(
                                    message._content_prompt(), call_id,
                                    message.image_sources)
                                output[output.index(message)] = messages_copy
                        push_tool_output(call_id, output)
                elif item_type == "reasoning":
                    ensure_no_pending()
                    flush_group()
                    content = item.get("content") or []
                    text = "\n".join(
                        entry.get("text", "") for entry in content
                        if isinstance(entry, dict))
                    if text:
                        if not (messages and isinstance(messages[-1], AssistantMessage)
                                and not messages[-1].content):
                            messages.append(AssistantMessage("", None, None))
                        last = messages[-1]
                        assert isinstance(last, AssistantMessage)
                        reasoning = last.reasoning_content
                        reasoning = (f"{reasoning}\n{text}" if reasoning is not None
                                     else text)
                        messages[-1] = AssistantMessage(
                            last.content, reasoning, last.tool_calls, last.prefix)
                elif item_type == "custom_tool_call":
                    call_id = validate_new_call_id(item.get("call_id"))
                    name = item.get("name")
                    text = item.get("input")
                    if not isinstance(name, str) or not isinstance(text, str):
                        raise ValueError("custom_tool_call needs name and input")
                    pending_calls.append(ToolCall(
                        call_id, name, json.dumps({"input": text}, ensure_ascii=False,
                                                  separators=(",", ":"))))
                elif item_type == "custom_tool_call_output":
                    call_id_raw = item.get("call_id")
                    call_id = mark_resolved(call_id_raw)
                    raw_output = item.get("output")
                    if raw_output is None:
                        output = [ToolMessage._from_prompt(Prompt(), call_id)]
                    else:
                        output = output_messages(raw_output, f"input[{item_index}]")
                        output = [ToolMessage._from_prompt(
                            message._content_prompt(), call_id, message.image_sources)
                            for message in output if isinstance(message, ToolMessage)]
                    push_tool_output(call_id, output)
                elif item_type == "web_search_call":
                    ensure_no_pending()
                    flush_group()
                elif item_type in ("tool_search_call", "tool_search_output"):
                    if not model_version.supports_mid_conversation_system():
                        continue
                    if item_type == "tool_search_call":
                        call_id = validate_new_call_id(item.get("call_id"))
                        args = item.get("arguments")
                        if not isinstance(args, dict):
                            raise ValueError("tool_search_call needs arguments object")
                        pending_calls.append(ToolCall(
                            call_id, "tool_search",
                            json.dumps(args, ensure_ascii=False,
                                       separators=(",", ":"))))
                    else:
                        call_id = mark_resolved(item.get("call_id"))
                        tools_list = item.get("tools") or []
                        content = _tool_search_output_content(tools_list)
                        output = [ToolMessage(content, call_id)]
                        discovered = tool_set["discovered_tools"].get(item_index) or []
                        if discovered:
                            output.append(SystemMessage._from_prompt(
                                Prompt(), (), discovered))
                        push_tool_output(call_id, output)
                continue
            if item_type == "message" or ("role" in item and item_type is None):
                if item_type == "message":
                    msg = item
                else:
                    msg = item
                ensure_no_pending()
                flush_group()
                push_message(msg, item_index)
                continue
            # Unsupported typed items are ignored.
        flush_group()
        ensure_no_pending()
        return messages


__all__ = [
    "ChatCompletionRequest", "ConversationRequest", "MessagesRequest",
    "ResponseOptions", "ResponsesRequest",
]
