"""DeepSeek V4 and V4.1 prompt rendering and token encoding.

The prompt templates, message normalization, tool-call rendering and special
token placement match the upstream Rust encodings.  Rendering returns a
:class:`RenderedPrompt` whose ``special_ranges`` are Python string indices.
"""
from __future__ import annotations

import json
from typing import Any, Iterable

from .core import (
    AssistantMessage,
    Conversation,
    LatestReminderMessage,
    Message,
    Prompt,
    RenderedPrompt,
    ResponseFormatSpec,
    SpecialToken,
    SpecialTokens,
    SystemMessage,
    ToolCall,
    ToolDefinition,
    ToolMessage,
    UserMessage,
    stringify_python_style,
    stringify_spaced,
)
from .tokens import DEFAULT_SPECIAL_TOKENS

ASSISTANT_SPECIAL_TOKENS = (
    SpecialToken.Ref,
    SpecialToken.RefEnd,
    SpecialToken.Box,
    SpecialToken.BoxEnd,
    SpecialToken.Point,
    SpecialToken.PointEnd,
    SpecialToken.Polygon,
    SpecialToken.PolygonEnd,
)

REASONING_EFFORT_HIGH = (
    "Reasoning Effort: Absolute maximum with no shortcuts permitted.\n"
    "You MUST be very thorough in your thinking and comprehensively decompose "
    "the problem to resolve the root cause, rigorously stress-testing your "
    "logic against all potential paths, edge cases, and adversarial "
    "scenarios.\nExplicitly write out your entire deliberation process, "
    "documenting every intermediate step, considered alternative, and rejected "
    "hypothesis to ensure absolutely no assumption is left unchecked.\n\n"
)
REASONING_EFFORT_MAX = (
    "Reasoning Effort: Beyond maximum — exhaustive, relentless, and "
    "uncompromising.\nYou MUST reason with the utmost depth and rigor, leaving "
    "absolutely nothing to chance: exhaustively decompose the problem into its "
    "most fundamental components, trace every causal chain to its root, and "
    "resolve the underlying cause rather than any surface symptom.\nDo not "
    "stop reasoning until you have independently verified the solution from "
    "multiple angles and are certain that no assumption remains unchecked and "
    "no error remains undiscovered.\n\n"
)
JSON_OBJECT_SYSTEM_PROMPT = (
    "You are a helpful assistant designed to output JSON.\n## Response Format:"
    "\n\nReply with JSON object ONLY."
)


class _Components:
    def __init__(self, tokenizer: Any = None,
                 special_tokens: SpecialTokens | None = None) -> None:
        self.tokenizer = tokenizer
        self.special_tokens = special_tokens or DEFAULT_SPECIAL_TOKENS
        self._spelling_to_token = {
            self.special_tokens.token(token): token for token in ASSISTANT_SPECIAL_TOKENS
        }

    def special(self, token: SpecialToken) -> str:
        return self.special_tokens.token(token)

    def push_assistant_content(self, prompt: Prompt, content: str) -> None:
        if not content:
            return
        # Match at the earliest position, preferring the order of
        # ASSISTANT_SPECIAL_TOKENS for equal-length prefixes.
        spellings = [self.special_tokens.token(token)
                     for token in ASSISTANT_SPECIAL_TOKENS]
        cursor = 0
        while cursor < len(content):
            best_start = None
            best_token = None
            for index, token in enumerate(ASSISTANT_SPECIAL_TOKENS):
                spelling = spellings[index]
                if not spelling:
                    continue
                found = content.find(spelling, cursor)
                if found < 0:
                    continue
                if (best_start is None or found < best_start
                        or (found == best_start and index <
                            ASSISTANT_SPECIAL_TOKENS.index(best_token))):
                    best_start = found
                    best_token = token
            if best_start is None or best_token is None:
                prompt.push_plain(content[cursor:])
                break
            prompt.push_plain(content[cursor:best_start])
            prompt.push_special(self.special(best_token))
            cursor = best_start + len(self.special(best_token))
        if cursor == len(content) and not content:
            return

    def encode(self, rendered: RenderedPrompt) -> list[int]:
        if self.tokenizer is None:
            raise RuntimeError("no tokenizer is attached to the encoding")
        encoder = getattr(self.tokenizer, "encode_ids", None)
        if not callable(encoder):
            raise TypeError("tokenizer must provide encode_ids(text, special_ranges)")
        try:
            return list(encoder(rendered.prompt, rendered.special_ranges))
        except RuntimeError:
            raise
        except Exception as exc:  # noqa: BLE001 - mirror EncodingError::Encode
            raise RuntimeError(f"failed to encode conversation: {exc}") from exc


def _parse_tool_call_arguments(tool_call: ToolCall) -> dict[str, Any]:
    try:
        value = json.loads(tool_call.arguments)
    except (ValueError, TypeError):
        return {"arguments": tool_call.arguments}
    if not isinstance(value, dict):
        return {"arguments": tool_call.arguments}
    return value


def _tool_definition_json(tool: ToolDefinition) -> dict[str, Any]:
    return {
        "name": tool.name,
        "description": tool.description if tool.description is not None else "",
        "parameters": tool.parameters,
    }


def _tool_call_instructions(components: _Components, block_name: str,
                            call_tag: str, parameter_tag: str) -> Prompt:
    dsml = SpecialToken.Dsml
    thinking_start = SpecialToken.ThinkingStart
    thinking_end = SpecialToken.ThinkingEnd
    prompt = Prompt()
    prompt.push_plain("## Tools\n\nYou have access to a set of tools to help answer the "
                      "user's question. You can invoke tools by writing a \"<")
    prompt.push_special(components.special(dsml))
    prompt.push_plain(block_name)
    prompt.push_plain(">\" block like the following:\n\n<")
    prompt.push_special(components.special(dsml))
    prompt.push_plain(block_name)
    prompt.push_plain(">\n<")
    prompt.push_special(components.special(dsml))
    prompt.push_plain(call_tag)
    prompt.push_plain(" name=\"$TOOL_NAME\">\n<")
    prompt.push_special(components.special(dsml))
    prompt.push_plain(parameter_tag)
    prompt.push_plain(" name=\"$PARAMETER_NAME\" string=\"true|false\">$PARAMETER_VALUE</")
    prompt.push_special(components.special(dsml))
    prompt.push_plain(parameter_tag)
    prompt.push_plain(">\n...\n</")
    prompt.push_special(components.special(dsml))
    prompt.push_plain(call_tag)
    prompt.push_plain(">\n<")
    prompt.push_special(components.special(dsml))
    prompt.push_plain(call_tag)
    prompt.push_plain(" name=\"$TOOL_NAME2\">\n...\n</")
    prompt.push_special(components.special(dsml))
    prompt.push_plain(call_tag)
    prompt.push_plain(">\n</")
    prompt.push_special(components.special(dsml))
    prompt.push_plain(block_name)
    prompt.push_plain(">\n\nString parameters should be specified as is and set "
                      "`string=\"true\"`. For all other types (numbers, booleans, "
                      "arrays, objects), pass the value in JSON format and set "
                      "`string=\"false\"`.\n\nIf thinking_mode is enabled (triggered "
                      "by ")
    prompt.push_special(components.special(thinking_start))
    prompt.push_plain("), you MUST output your complete reasoning inside ")
    prompt.push_special(components.special(thinking_start))
    prompt.push_plain("...")
    prompt.push_special(components.special(thinking_end))
    prompt.push_plain(" BEFORE any tool calls or final response.\n\nOtherwise, output "
                      "directly after ")
    prompt.push_special(components.special(thinking_end))
    prompt.push_plain(" with tool calls or final response.\n\n### Available Tool Schemas\n\n")
    return prompt


def _renders_tool_prompt(conversation: Conversation) -> bool:
    return conversation.tool_choice != "none" and bool(conversation.tools)


def _is_prefix_continuation(messages: list[Message]) -> bool:
    return bool(messages) and isinstance(messages[-1], AssistantMessage) and messages[-1].prefix


def _collect_image_sources(messages: Iterable[Message]):
    sources = []
    for message in messages:
        if isinstance(message, (SystemMessage, UserMessage, ToolMessage)):
            sources.extend(message.image_sources)
    return sources


def _into_rendered(prompt: Prompt, messages: list[Message]) -> RenderedPrompt:
    return RenderedPrompt(prompt.as_str(), prompt.special_ranges,
                          _collect_image_sources(messages))


# --------------------------------------------------------------------------- #
# V4
# --------------------------------------------------------------------------- #
def _normalize_v4(messages: Iterable[Message]) -> list[Message]:
    system_messages: list[Message] = []
    other_messages: list[Message] = []
    for message in messages:
        if isinstance(message, SystemMessage):
            if message.content:
                system_messages.append(SystemMessage._from_prompt(
                    message._content_prompt(), message.image_sources, message.tools))
        elif (other_messages and isinstance(other_messages[-1], UserMessage)
              and isinstance(message, UserMessage)):
            previous = other_messages[-1]
            content = previous._content_prompt().copy()
            if message.content:
                if not content.is_empty():
                    content.push_plain("\n\n")
                content += message._content_prompt()
            images = previous.image_sources + message.image_sources
            other_messages[-1] = UserMessage._from_prompt(content, images)
        else:
            other_messages.append(message)

    # Sort assistant tool calls by ID, then each following tool-result range by
    # tool call ID (missing ID first, tool results before other messages).
    for index, message in enumerate(other_messages):
        if isinstance(message, AssistantMessage) and message.tool_calls is not None:
            calls = sorted(message.tool_calls, key=lambda call: call.id)
            other_messages[index] = AssistantMessage(
                message.content, message.reasoning_content, calls, message.prefix)
    ranges: list[tuple[int, int]] = []
    for index, message in enumerate(other_messages):
        if isinstance(message, AssistantMessage) and message.tool_calls is not None:
            count = len(message.tool_calls)
            if count:
                ranges.append((index + 1, index + 1 + count))
    for start, end in ranges:
        if end > len(other_messages):
            continue
        chunk = other_messages[start:end]

        def key(item: Message):
            if isinstance(item, ToolMessage):
                return (0, item.tool_call_id or "")
            return (1, "")
        chunk.sort(key=key)
        other_messages[start:end] = chunk
    return system_messages + other_messages


def _add_system_messages_v4(messages: list[Message], tool_prompt: Prompt | None,
                            response_format: ResponseFormatSpec) -> None:
    format_prompt: Prompt | None = None
    if response_format.kind == "json_object":
        format_prompt = Prompt.plain(JSON_OBJECT_SYSTEM_PROMPT)
    elif response_format.kind == "json_schema":
        schema = stringify_spaced(response_format.schema)
        format_prompt = Prompt.plain(
            "## Response Format:\n\nYou MUST strictly adhere to the following schema "
            f"to reply:\n{schema}")
    if tool_prompt is None and format_prompt is None:
        return
    index = next((i for i, message in enumerate(messages)
                  if not isinstance(message, SystemMessage)), len(messages))
    if index == 0:
        messages.insert(0, SystemMessage._from_prompt(Prompt()))
        index = 1
    for content in (tool_prompt, format_prompt):
        if content is not None:
            messages.insert(index, SystemMessage._from_prompt(content))
            index += 1


class DeepseekV4Encoding:
    """The DeepSeek V4 prompt encoding."""

    def __init__(self, *, _components: _Components | None = None) -> None:
        self._components = _components or _Components()

    def with_tokenizer(self, tokenizer: Any) -> "DeepseekV4Encoding":
        return DeepseekV4Encoding(_components=_Components(
            tokenizer, self._components.special_tokens))

    def with_special_tokens(self, special_tokens: SpecialTokens) -> "DeepseekV4Encoding":
        if not isinstance(special_tokens, SpecialTokens):
            raise TypeError("special_tokens must be a SpecialTokens")
        return DeepseekV4Encoding(_components=_Components(
            self._components.tokenizer, special_tokens))

    def encode(self, conversation: Conversation) -> list[int]:
        return self._components.encode(self.render_conversation(conversation))

    def _render_tool_prompt(self, tools: list[ToolDefinition]) -> Prompt:
        prompt = _tool_call_instructions(
            self._components, "tool_calls", "invoke", "parameter")
        for tool in tools:
            if tool.defer_loading:
                continue
            prompt.push_plain(stringify_spaced(_tool_definition_json(tool)))
            prompt.push_plain("\n")
        prompt.push_plain(
            "\nYou MUST strictly follow the above defined tool name and parameter "
            "schemas to invoke tool calls.\n")
        return prompt

    def _push_tool_calls(self, prompt: Prompt, tool_calls: list[ToolCall]) -> None:
        dsml = self._components.special(SpecialToken.Dsml)
        prompt.push_plain("\n\n<")
        prompt.push_special(dsml)
        prompt.push_plain("tool_calls>\n")
        for tool_call in tool_calls:
            prompt.push_plain("<")
            prompt.push_special(dsml)
            prompt.push_plain(f"invoke name=\"{tool_call.name}\">\n")
            for key, value in _parse_tool_call_arguments(tool_call).items():
                if isinstance(value, str):
                    is_str, rendered = "true", value
                else:
                    is_str, rendered = "false", stringify_spaced(value)
                prompt.push_plain("<")
                prompt.push_special(dsml)
                prompt.push_plain(f"parameter name=\"{key}\" string=\"{is_str}\">")
                prompt.push_plain(rendered)
                prompt.push_plain("</")
                prompt.push_special(dsml)
                prompt.push_plain("parameter>\n")
            prompt.push_plain("</")
            prompt.push_special(dsml)
            prompt.push_plain("invoke>\n")
        prompt.push_plain("</")
        prompt.push_special(dsml)
        prompt.push_plain("tool_calls>")

    def render_conversation(self, conversation: Conversation) -> RenderedPrompt:
        messages = _normalize_v4(conversation.messages)
        renders_tool_prompt = _renders_tool_prompt(conversation)
        _add_system_messages_v4(
            messages,
            self._render_tool_prompt(conversation.tools) if renders_tool_prompt else None,
            conversation.response_format_spec(),
        )
        drop_thinking = not renders_tool_prompt
        thinking_mode = conversation.thinking_mode
        prompt = Prompt()
        prompt.push_special(self._components.special(SpecialToken.Bos))
        if thinking_mode:
            effort = conversation.reasoning_effort
            if effort == "max":
                prompt.push_plain(REASONING_EFFORT_MAX)
            elif effort == "low":
                pass
            else:
                prompt.push_plain(REASONING_EFFORT_HIGH)
        has_system = False
        previous_is_user = False
        previous_is_tool = False
        for index, message in enumerate(messages):
            if isinstance(message, SystemMessage):
                if has_system:
                    prompt.push_plain("\n\n")
                prompt += message._content_prompt()
                has_system = True
            elif isinstance(message, UserMessage):
                if previous_is_user or previous_is_tool:
                    prompt.push_plain("\n\n")
                else:
                    prompt.push_special(self._components.special(SpecialToken.User))
                prompt += message._content_prompt()
            elif isinstance(message, AssistantMessage):
                prompt.push_special(self._components.special(SpecialToken.Assistant))
                if (message.reasoning_content is not None
                        and (message.prefix or not drop_thinking)):
                    prompt.push_special(
                        self._components.special(SpecialToken.ThinkingStart))
                    self._components.push_assistant_content(
                        prompt, message.reasoning_content)
                if (not thinking_mode or not message.prefix or message.content):
                    prompt.push_special(
                        self._components.special(SpecialToken.ThinkingEnd))
                self._components.push_assistant_content(prompt, message.content)
                if message.tool_calls is not None:
                    self._push_tool_calls(prompt, message.tool_calls)
                if index + 1 < len(messages) or not message.prefix:
                    prompt.push_special(self._components.special(SpecialToken.Eos))
            elif isinstance(message, ToolMessage):
                if previous_is_tool:
                    prompt.push_plain("\n\n")
                else:
                    prompt.push_special(self._components.special(SpecialToken.User))
                prompt.push_plain("<tool_result>")
                prompt += message._content_prompt()
                prompt.push_plain("</tool_result>")
            elif isinstance(message, LatestReminderMessage):
                prompt.push_special(
                    self._components.special(SpecialToken.LatestReminder))
                prompt.push_plain(message.content)
            previous_is_user = isinstance(message, UserMessage)
            previous_is_tool = isinstance(message, ToolMessage)
        if not _is_prefix_continuation(messages):
            prompt.push_special(self._components.special(SpecialToken.Assistant))
            marker = (SpecialToken.ThinkingStart if thinking_mode
                      else SpecialToken.ThinkingEnd)
            prompt.push_special(self._components.special(marker))
        if conversation.tool_choice == "required" and renders_tool_prompt:
            prompt.push_plain("\n\n<")
            prompt.push_special(self._components.special(SpecialToken.Dsml))
            prompt.push_plain("tool_calls>\n")
        return _into_rendered(prompt, messages)


# --------------------------------------------------------------------------- #
# V4.1
# --------------------------------------------------------------------------- #
TOOL_CALLS_BLOCK_NAME = " calls"
TOOL_CALL_TAG_NAME = " invoke"
TOOL_PARAMETER_TAG_NAME = " parameter"


def _reasoning_effort_template(effort: str | None) -> str:
    score = {"low": "50", "max": "100"}.get(effort or "", "75")
    return (f"Reasoning Effort: {score} (range 1-100, the higher the value, the "
            "more thorough the reasoning)\n\n")


def _normalize_v41(messages: Iterable[Message]) -> list[Message]:
    normalized: list[Message] = []
    for message in messages:
        if (normalized and isinstance(normalized[-1], UserMessage)
                and isinstance(message, UserMessage)):
            previous = normalized[-1]
            content = previous._content_prompt().copy()
            content.push_plain("\n\n")
            content += message._content_prompt()
            normalized[-1] = UserMessage._from_prompt(
                content, previous.image_sources + message.image_sources)
        elif (normalized and isinstance(normalized[-1], LatestReminderMessage)
              and isinstance(message, LatestReminderMessage)):
            continue
        else:
            normalized.append(message)
    _sort_tool_results_by_call_order(normalized)
    return normalized


def _sort_tool_results_by_call_order(messages: list[Message]) -> None:
    call_ids_in_order: list[str] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        if (isinstance(message, AssistantMessage) and message.tool_calls):
            call_ids_in_order = [call.id for call in message.tool_calls]
            index += 1
        elif isinstance(message, (UserMessage, ToolMessage)):
            start = index
            while index < len(messages) and isinstance(
                    messages[index], (UserMessage, ToolMessage)):
                index += 1
            result_indices = [
                result_index for result_index in range(start, index)
                if isinstance(messages[result_index], ToolMessage)
                and messages[result_index].tool_call_id is not None
            ]
            if len(result_indices) > 1 and call_ids_in_order:
                tools = [messages[i] for i in result_indices]

                def key(item: ToolMessage):
                    if item.tool_call_id in call_ids_in_order:
                        return call_ids_in_order.index(item.tool_call_id)
                    return 0
                tools.sort(key=key)
                for slot, tool in zip(result_indices, tools):
                    messages[slot] = tool
        else:
            index += 1


def _strip_tool_call_arguments_dict(tool_calls: list[ToolCall]):
    return tool_calls


class DeepseekV41Encoding:
    """The DeepSeek V4.1 prompt encoding."""

    def __init__(self, *, _components: _Components | None = None) -> None:
        self._components = _components or _Components()

    def with_tokenizer(self, tokenizer: Any) -> "DeepseekV41Encoding":
        return DeepseekV41Encoding(_components=_Components(
            tokenizer, self._components.special_tokens))

    def with_special_tokens(self, special_tokens: SpecialTokens) -> "DeepseekV41Encoding":
        if not isinstance(special_tokens, SpecialTokens):
            raise TypeError("special_tokens must be a SpecialTokens")
        return DeepseekV41Encoding(_components=_Components(
            self._components.tokenizer, special_tokens))

    def encode(self, conversation: Conversation) -> list[int]:
        return self._components.encode(self.render_conversation(conversation))

    def _render_tool_prompt(self, tools: list[ToolDefinition]) -> Prompt:
        schemas = "\n".join(
            stringify_python_style(_tool_definition_json(tool))
            for tool in tools if not tool.defer_loading)
        prompt = _tool_call_instructions(
            self._components, TOOL_CALLS_BLOCK_NAME, TOOL_CALL_TAG_NAME,
            TOOL_PARAMETER_TAG_NAME)
        prompt.push_plain(schemas)
        prompt.push_plain(
            "\n\nYou MUST strictly follow the above defined tool name and "
            "parameter schemas to invoke tool calls.\n")
        return prompt

    def _render_tool_calls(self, tool_calls: list[ToolCall]) -> Prompt:
        dsml = self._components.special(SpecialToken.Dsml)
        invocations = Prompt()
        for index, tool_call in enumerate(tool_calls):
            if index > 0:
                invocations.push_plain("\n")
            arguments = Prompt()
            for arg_index, (key, value) in enumerate(
                    _parse_tool_call_arguments(tool_call).items()):
                if isinstance(value, str):
                    is_str, rendered = "true", value
                else:
                    is_str, rendered = "false", stringify_python_style(value)
                if arg_index > 0:
                    arguments.push_plain("\n")
                arguments.push_plain("<")
                arguments.push_special(dsml)
                arguments.push_plain(
                    f"{TOOL_PARAMETER_TAG_NAME} name=\"{key}\" string=\"{is_str}\">")
                arguments.push_plain(rendered)
                arguments.push_plain("</")
                arguments.push_special(dsml)
                arguments.push_plain(f"{TOOL_PARAMETER_TAG_NAME}>")
            invocations.push_plain("<")
            invocations.push_special(dsml)
            invocations.push_plain(
                f"{TOOL_CALL_TAG_NAME} name=\"{tool_call.name}\">\n")
            invocations += arguments
            invocations.push_plain("\n</")
            invocations.push_special(dsml)
            invocations.push_plain(f"{TOOL_CALL_TAG_NAME}>")
        prompt = Prompt()
        prompt.push_plain("\n\n<")
        prompt.push_special(dsml)
        prompt.push_plain(f"{TOOL_CALLS_BLOCK_NAME}>\n")
        prompt += invocations
        prompt.push_plain("\n</")
        prompt.push_special(dsml)
        prompt.push_plain(f"{TOOL_CALLS_BLOCK_NAME}>")
        return prompt

    def _render_message(self, index: int, messages: list[Message],
                        thinking_mode: bool, reasoning_effort: str | None,
                        drop_thinking: bool) -> Prompt:
        message = messages[index]
        previous = messages[index - 1] if index > 0 else None
        effort_prompt = (_reasoning_effort_template(reasoning_effort)
                         if index == 0 and thinking_mode else "")
        prompt = Prompt()
        if index == 0 and (effort_prompt or isinstance(message, SystemMessage)):
            prompt.push_special(self._components.special(SpecialToken.System))
        if effort_prompt:
            prompt.push_plain(effort_prompt)

        def user_or_separator(target: Prompt) -> None:
            if isinstance(previous, (UserMessage, ToolMessage)):
                target.push_plain("\n\n")
            else:
                target.push_special(self._components.special(SpecialToken.User))

        if isinstance(message, SystemMessage):
            if index > 0:
                prompt.push_special(self._components.special(SpecialToken.System))
            prompt += message._content_prompt()
            if message.tools:
                schemas = "\n".join(
                    stringify_python_style(_tool_definition_json(tool))
                    for tool in message.tools)
                prompt.push_plain(f"\n\n### Updated Tool Schemas\n\n{schemas}")
        elif isinstance(message, UserMessage):
            user_or_separator(prompt)
            prompt += message._content_prompt()
        elif isinstance(message, LatestReminderMessage):
            prompt.push_special(self._components.special(SpecialToken.LatestReminder))
            prompt.push_plain(message.content)
        elif isinstance(message, ToolMessage):
            user_or_separator(prompt)
            prompt.push_plain("<tool_result>")
            prompt += message._content_prompt()
            prompt.push_plain("</tool_result>")
        elif isinstance(message, AssistantMessage):
            tool_calls_prompt = (self._render_tool_calls(message.tool_calls)
                                 if message.tool_calls else Prompt())
            renders_reasoning = (thinking_mode and index > 0
                                 and (not drop_thinking or message.prefix))
            reasoning_block = Prompt()
            if renders_reasoning:
                if message.reasoning_content is not None:
                    self._components.push_assistant_content(
                        reasoning_block, message.reasoning_content)
                if not (message.prefix and not message.content
                        and tool_calls_prompt.is_empty()):
                    reasoning_block.push_special(
                        self._components.special(SpecialToken.ThinkingEnd))
            marker = (SpecialToken.ThinkingStart
                      if (not reasoning_block.is_empty()
                          or (renders_reasoning and message.prefix))
                      else SpecialToken.ThinkingEnd)
            prompt.push_special(self._components.special(SpecialToken.Assistant))
            prompt.push_special(self._components.special(marker))
            prompt += reasoning_block
            self._components.push_assistant_content(prompt, message.content)
            prompt += tool_calls_prompt
            if not message.prefix:
                prompt.push_special(self._components.special(SpecialToken.Eos))
        return prompt

    def render_conversation(self, conversation: Conversation) -> RenderedPrompt:
        messages = _normalize_v41(conversation.messages)
        renders_tool_prompt = _renders_tool_prompt(conversation)
        response_format = conversation.response_format_spec()
        format_value = None
        if response_format.kind == "json_object":
            format_value = {"type": "json_object"}
        elif response_format.kind == "json_schema":
            format_value = response_format.schema
        if renders_tool_prompt or format_value is not None:
            if not messages or not isinstance(messages[0], SystemMessage):
                messages.insert(0, SystemMessage._from_prompt(Prompt()))
            first = messages[0]
            content = first._content_prompt().copy()
            if renders_tool_prompt:
                content.push_plain("\n\n")
                content += self._render_tool_prompt(conversation.tools)
            if format_value is not None:
                schema = stringify_python_style(format_value)
                content.push_plain(
                    "\n\n## Response Format:\n\nYou MUST strictly adhere to the "
                    f"following schema to reply:\n{schema}")
            messages[0] = SystemMessage._from_prompt(
                content, first.image_sources, first.tools)
        drop_thinking = not renders_tool_prompt
        prompt = Prompt()
        prompt.push_special(self._components.special(SpecialToken.Bos))
        for index in range(len(messages)):
            prompt += self._render_message(
                index, messages, conversation.thinking_mode,
                conversation.reasoning_effort, drop_thinking)
        if not _is_prefix_continuation(messages):
            prompt.push_special(self._components.special(SpecialToken.Assistant))
            marker = (SpecialToken.ThinkingStart if conversation.thinking_mode
                      else SpecialToken.ThinkingEnd)
            prompt.push_special(self._components.special(marker))
        if conversation.tool_choice == "required" and renders_tool_prompt:
            prompt.push_plain("\n\n<")
            prompt.push_special(self._components.special(SpecialToken.Dsml))
            prompt.push_plain(f"{TOOL_CALLS_BLOCK_NAME}>\n")
        return _into_rendered(prompt, messages)


__all__ = ["DeepseekV4Encoding", "DeepseekV41Encoding"]
