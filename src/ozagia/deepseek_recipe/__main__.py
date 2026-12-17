"""Command-line helper for DeepSeek V4 / V4.1 request conversion and rendering.

Examples::

    python -m ozagia.deepseek_recipe render --request request.json
    python -m ozagia.deepseek_recipe render --request request.json --prompt-only
    python -m ozagia.deepseek_recipe convert --request request.json --protocol chat

The request is read from a file or stdin (``-``).  No model, network or target
repository is accessed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import (
    ChatCompletionRequest,
    ConversionError,
    ConversionOptions,
    DeepseekV4Encoding,
    DeepseekV41Encoding,
    MessagesRequest,
    ModelVersion,
    ResponsesRequest,
)

PROTOCOLS = ("auto", "chat", "messages", "responses")


def _load_request(path: str) -> dict[str, Any]:
    if path == "-":
        raw = sys.stdin.read()
    else:
        raw = Path(path).read_text(encoding="utf-8")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("request must be a JSON object")
    return value


def _detect_protocol(body: dict[str, Any]) -> str:
    if "input" in body:
        return "responses"
    if body.get("protocol") == "messages":
        return "messages"
    if isinstance(body.get("system"), (str, list)):
        return "messages"
    messages = body.get("messages")
    if isinstance(messages, list):
        for message in messages:
            if isinstance(message, dict) and isinstance(message.get("content"), list):
                for block in message["content"]:
                    if isinstance(block, dict) and block.get("type") in (
                            "tool_use", "tool_result", "thinking", "image"):
                        return "messages"
    return "chat"


def _request_type(protocol: str, body: dict[str, Any]):
    protocol = _detect_protocol(body) if protocol == "auto" else protocol
    if protocol == "chat":
        return protocol, ChatCompletionRequest(body)
    if protocol == "messages":
        return protocol, MessagesRequest(body)
    if protocol == "responses":
        return protocol, ResponsesRequest(body)
    raise ValueError(f"unknown protocol {protocol!r}")


def _options(body: dict[str, Any], model_version: str | None) -> ConversionOptions:
    options = ConversionOptions()
    if model_version:
        mapping = {
            "v4": ModelVersion.DeepseekV4Pro,
            "deepseek-v4": ModelVersion.DeepseekV4Pro,
            "deepseek-v4-pro": ModelVersion.DeepseekV4Pro,
            "v41": ModelVersion.DeepseekV41Flash,
            "v4.1": ModelVersion.DeepseekV41Flash,
            "deepseek-v4.1": ModelVersion.DeepseekV41Flash,
            "deepseek-v4.1-flash": ModelVersion.DeepseekV41Flash,
        }
        version = mapping.get(model_version.lower())
        if version is None:
            raise ValueError("--model-version must be v4 or v41")
        model = body.get("model")
        if not isinstance(model, str):
            raise ValueError("request needs a model name")
        options = options.with_model_alias(model, version)
    return options


def _encode_options(options: ConversionOptions):
    return {
        "default_thinking_mode": options.default_thinking_mode,
        "reasoning_content_behavior": options.reasoning_content_behavior.value,
        "responses_web_search": options.responses_web_search.value,
        "messages_web_search": options.messages_web_search.value,
        "thinking_max_tokens_upper_bound": options.thinking_max_tokens_upper_bound,
        "non_thinking_max_tokens_upper_bound": options.non_thinking_max_tokens_upper_bound,
        "model_versions_by_name": {
            name: version.name for name, version in options.model_versions_by_name.items()},
    }


def _encode_conversation(converted) -> dict[str, Any]:
    conversation = converted.conversation
    messages = []
    for message in conversation.messages:
        row: dict[str, Any] = {"role": message.role, "content": message.content}
        if message.role == "assistant":
            if message.reasoning_content is not None:
                row["reasoning_content"] = message.reasoning_content
            if message.tool_calls is not None:
                row["tool_calls"] = [
                    {"id": call.id, "name": call.name, "arguments": call.arguments}
                    for call in message.tool_calls]
            if message.prefix:
                row["prefix"] = True
        if message.role == "tool":
            row["tool_call_id"] = message.tool_call_id
        if message.image_sources:
            row["image_sources"] = len(message.image_sources)
            row["image_paths"] = [source.path for source in message.image_sources]
        if getattr(message, "tools", None):
            row["tools"] = [tool.name for tool in message.tools]
        messages.append(row)
    options = converted.inference_options
    parsing = converted.parsing_options
    return {
        "model_version": converted.model_version.name,
        "conversation": {
            "messages": messages,
            "thinking_mode": conversation.thinking_mode,
            "tools": [
                {"name": tool.name, "description": tool.description,
                 "parameters": tool.parameters, "strict": tool.strict,
                 "defer_loading": tool.defer_loading}
                for tool in conversation.tools],
            "tool_choice": conversation.tool_choice,
            "reasoning_effort": conversation.reasoning_effort,
            "response_format": conversation.response_format,
            "response_schema": conversation.response_schema,
            "response_regex": conversation.response_regex,
        },
        "inference_options": {
            "max_tokens": options.max_tokens,
            "temperature": options.temperature,
            "top_p": options.top_p,
            "logprobs": options.logprobs,
            "top_logprobs": options.top_logprobs,
            "seed": options.seed,
            "output_constraint": (
                {"kind": options.output_constraint.kind,
                 "schema": options.output_constraint.schema}
                if options.output_constraint else None),
        },
        "parsing_options": {
            "parse_tool_calls": parsing.parse_tool_calls,
            "starts_in_tool_calls": parsing.starts_in_tool_calls,
            "parse_json_output": parsing.parse_json_output,
            "thinking_initial_stage": (
                parsing.thinking_initial_stage.name
                if parsing.thinking_initial_stage else None),
            "stop_sequences": list(parsing.stop_sequences),
        },
        "stream": converted.stream,
    }


def _render(command: str, body: dict[str, Any], protocol: str,
            model_version: str | None, prompt_only: bool) -> int:
    options = _options(body, model_version)
    detected, request = _request_type(protocol, body)
    converted = request.convert(options)
    if command == "convert":
        print(json.dumps({
            "protocol": detected,
            **_encode_conversation(converted),
            "conversion_options": _encode_options(options),
        }, ensure_ascii=False, indent=2))
        return 0
    encoding = (DeepseekV41Encoding()
                if converted.model_version is ModelVersion.DeepseekV41Flash
                else DeepseekV4Encoding())
    rendered = encoding.render_conversation(converted.conversation)
    if prompt_only:
        sys.stdout.write(rendered.prompt)
        return 0
    print(json.dumps({
        "protocol": detected,
        **_encode_conversation(converted),
        "prompt": rendered.prompt,
        "special_ranges": [list(item) for item in rendered.special_ranges],
        "image_sources": [
            {"kind": source.kind, "detail": source.detail, "path": source.path,
             **({"url": source.url} if source.url is not None else {}),
             **({"data_url": source.data_url} if source.data_url is not None else {})}
            for source in rendered.image_sources],
    }, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ozagia.deepseek_recipe",
        description="Convert DeepSeek API requests and render V4/V4.1 prompts.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
            ("render", "render a request into a DeepSeek prompt"),
            ("convert", "show the converted conversation and request options")):
        child = sub.add_parser(name, help=help_text)
        child.add_argument("--request", "-r", default="-",
                           help="request JSON file, or - for stdin")
        child.add_argument("--protocol", choices=PROTOCOLS, default="auto")
        child.add_argument("--model-version", choices=("v4", "v41"),
                           help="override the model version mapping")
        if name == "render":
            child.add_argument("--prompt-only", action="store_true",
                               help="print only the raw prompt string")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        body = _load_request(args.request)
        return _render(args.command, body, args.protocol, args.model_version,
                       getattr(args, "prompt_only", False))
    except (OSError, ValueError, ConversionError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
