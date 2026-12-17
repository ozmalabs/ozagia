"""Incremental model-output parsing and protocol stream processing.

This is a synchronous pure-Python port of ``deepseek-recipe``'s output parser,
stream decoder and processor.  It recognizes thinking content, DSML tool-call
markup, fenced or bare JSON output and stop sequences, including markers split
across chunks.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Sequence

from .core import SpecialToken, SpecialTokens
from .tokens import DEFAULT_SPECIAL_TOKENS


# --------------------------------------------------------------------------- #
# Options and inference chunks
# --------------------------------------------------------------------------- #
class ThinkingInitialStage(Enum):
    ReasoningStart = "reasoning_start"
    ReasoningContinuation = "reasoning_continuation"
    ContentContinuation = "content_continuation"

    def starts_in_reasoning(self) -> bool:
        return self in (ThinkingInitialStage.ReasoningStart,
                        ThinkingInitialStage.ReasoningContinuation)


class ParsingOptions:
    """Settings for parsing backend output."""

    def __init__(
        self,
        *,
        parse_tool_calls: bool = True,
        starts_in_tool_calls: bool = False,
        parse_json_output: bool = False,
        thinking_initial_stage: ThinkingInitialStage | None = None,
        stop_sequences: Iterable[str] | None = None,
        special_tokens: SpecialTokens | None = None,
    ) -> None:
        self.parse_tool_calls = bool(parse_tool_calls)
        self.starts_in_tool_calls = bool(starts_in_tool_calls)
        self.parse_json_output = bool(parse_json_output)
        if thinking_initial_stage is not None and not isinstance(
                thinking_initial_stage, ThinkingInitialStage):
            raise TypeError("thinking_initial_stage must be a ThinkingInitialStage or None")
        self.thinking_initial_stage = thinking_initial_stage
        self.stop_sequences = [str(value) for value in (stop_sequences or [])]
        self.special_tokens = (special_tokens if special_tokens is not None
                               else DEFAULT_SPECIAL_TOKENS)

    def _copy(self) -> "ParsingOptions":
        return ParsingOptions(
            parse_tool_calls=self.parse_tool_calls,
            starts_in_tool_calls=self.starts_in_tool_calls,
            parse_json_output=self.parse_json_output,
            thinking_initial_stage=self.thinking_initial_stage,
            stop_sequences=list(self.stop_sequences),
            special_tokens=self.special_tokens,
        )


@dataclass(frozen=True)
class PromptUsage:
    prompt_tokens: int = 0
    prompt_cache_hit_tokens: int = 0


class InferenceFinishReason(Enum):
    Stop = "stop"
    Length = "length"
    ContentFilter = "content_filter"


class FinishReason(Enum):
    Stop = "stop"
    Length = "length"
    ToolCalls = "tool_calls"
    StopSequence = "stop_sequence"
    ContentFilter = "content_filter"
    EndOfStream = "end_of_stream"


@dataclass
class CompletionUsage:
    completion_tokens: int = 0
    reasoning_tokens: int | None = None


@dataclass(frozen=True)
class TokenLogprob:
    token: str
    logprob: float
    bytes: bytes
    top_logprobs: list["TopLogprob"]


@dataclass(frozen=True)
class TopLogprob:
    token: str
    logprob: float
    bytes: bytes


class InferenceChunk:
    """One backend inference chunk: ready, text, tokens or finish."""

    def __init__(self, kind: str, **fields: Any) -> None:
        self._kind = kind
        self._fields = fields

    @staticmethod
    def ready(*, prompt_usage: PromptUsage | None = None,
              system_fingerprint: str | None = None) -> "InferenceChunk":
        if prompt_usage is not None and not isinstance(prompt_usage, PromptUsage):
            raise TypeError("prompt_usage must be a PromptUsage")
        return InferenceChunk("ready", prompt_usage=prompt_usage or PromptUsage(),
                              system_fingerprint=system_fingerprint)

    @staticmethod
    def text(content: str, token_count: int = 0) -> "InferenceChunk":
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        return InferenceChunk("text", content=content, token_count=int(token_count))

    @staticmethod
    def tokens(token_ids: Sequence[int],
               logprobs: Sequence[tuple[float, Sequence[tuple[int, float]]]]
               | None = None) -> "InferenceChunk":
        ids = [int(value) for value in token_ids]
        parsed = None
        if logprobs is not None:
            parsed = []
            for entry in logprobs:
                logprob, alternatives = entry
                parsed.append((float(logprob), [(int(tid), float(value))
                                                for tid, value in alternatives]))
        return InferenceChunk("tokens", token_ids=ids, logprobs=parsed)

    @staticmethod
    def finish(finish_reason: InferenceFinishReason) -> "InferenceChunk":
        if not isinstance(finish_reason, InferenceFinishReason):
            raise TypeError("finish_reason must be an InferenceFinishReason")
        return InferenceChunk("finish", finish_reason=finish_reason)

    @property
    def kind(self) -> str:
        return self._kind

    @property
    def content(self) -> str | None:
        return self._fields.get("content") if self._kind == "text" else None

    @property
    def token_ids(self) -> list[int] | None:
        value = self._fields.get("token_ids")
        return list(value) if self._kind == "tokens" else None

    @property
    def finish_reason(self) -> InferenceFinishReason | None:
        return self._fields.get("finish_reason") if self._kind == "finish" else None

    @property
    def prompt_usage(self) -> PromptUsage | None:
        return self._fields.get("prompt_usage") if self._kind == "ready" else None

    @property
    def token_count(self) -> int | None:
        return self._fields.get("token_count") if self._kind == "text" else None

    @property
    def system_fingerprint(self) -> str | None:
        return self._fields.get("system_fingerprint") if self._kind == "ready" else None


# --------------------------------------------------------------------------- #
# Output chunks
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class OutputChunk:
    kind: str
    content: str = ""
    logprobs: tuple[TokenLogprob, ...] | None = None
    tool_name: str = ""
    finish_reason: FinishReason = FinishReason.Stop
    stop_sequence: str | None = None
    completion_usage: CompletionUsage = field(default_factory=CompletionUsage)
    system_fingerprint: str | None = None
    prompt_usage: PromptUsage = field(default_factory=PromptUsage)


# --------------------------------------------------------------------------- #
# Output parser (ported state machine)
# --------------------------------------------------------------------------- #
# Actions are tuples so equal actions compare equal for segment merging.
CONTENT = ("content",)
TO_SPACE = ("to_space",)
SKIP = ("skip",)
SKIP_INVALID_EXTRA = ("skip_invalid", "extra_end_of_thinking")
SKIP_INVALID_AFTER = ("skip_invalid", "content_after_finished")
STOP_SEQUENCE = ("stop_sequence",)
TOOL_CALL_BEGIN = ("tool_call_begin",)
TOOL_NAME = ("tool_name",)
TOOL_NAME_END = ("tool_name_end",)
REASONING = ("reasoning",)


def label_args(label: str) -> tuple:
    return ("label_tool_call_arguments", label)


def tool_args_text(is_string: bool) -> tuple:
    return ("tool_call_arguments_text", is_string)


def tool_args_end(closing: str) -> tuple:
    return ("tool_call_arguments_end", closing)


def label_action(label: str) -> tuple:
    return ("label", label)


_ARGUMENT_LABELS = {
    "object_open": "{",
    "argument_separator": ", ",
    "key_value_separator": ": ",
    "string_open": '"',
    "string_close": '"',
}


class _ChunkKind(Enum):
    Text = "text"
    PlainTokens = "plain_tokens"
    SpecialToken = "special_token"


# Pattern is a tuple of (character, is_special) units.
Pattern = tuple[tuple[str, bool], ...]


def _pattern(segments: Sequence[tuple[str, bool]]) -> Pattern:
    return tuple((ch, is_special) for text, is_special in segments for ch in text)


def _plain_pattern(text: str) -> Pattern:
    return _pattern([(text, False)])


def _unit_matches(unit: tuple[str, bool], ch: str, kind: _ChunkKind) -> bool:
    pattern_ch, is_special = unit
    if pattern_ch != ch:
        return False
    if kind is _ChunkKind.Text:
        return True
    if kind is _ChunkKind.PlainTokens:
        return not is_special
    return is_special


def _kmp_table(pattern: Pattern) -> list[int]:
    table = [0] * len(pattern)
    length = 0
    index = 1
    while index < len(pattern):
        if pattern[index] == pattern[length]:
            length += 1
            table[index] = length
            index += 1
        elif length:
            length = table[length - 1]
        else:
            table[index] = 0
            index += 1
    return table


def _kmp_next(pattern: Pattern, table: list[int], matched: int, ch: str,
              kind: _ChunkKind) -> int:
    def matches(at: int) -> bool:
        return at < len(pattern) and _unit_matches(pattern[at], ch, kind)

    while matched > 0 and not matches(matched):
        matched = table[matched - 1]
    if matches(matched):
        matched += 1
    return matched


class _MatchState:
    def __init__(self, pattern_spec: tuple[str, Any], pattern: Pattern,
                 table: list[int]) -> None:
        self.spec = pattern_spec
        self.pattern = pattern
        self.table = table
        self.matched = 0
        self.newline_count = 0
        self.first_byte = True
        self.matched_leading = False

    def feed(self, ch: str, kind: _ChunkKind) -> bool:
        if self.spec[0] == "marker":
            self.matched = _kmp_next(self.pattern, self.table, self.matched, ch, kind)
            return self.matched == len(self.pattern)
        if self.spec[0] == "newlines_marker":
            if self.matched == 0 and ch == "\n":
                self.newline_count += 1
            else:
                nxt = _kmp_next(self.pattern, self.table, self.matched, ch, kind)
                if nxt <= self.matched:
                    self.newline_count = 0
                self.matched = nxt
            return self.matched == len(self.pattern)
        # Leading newline: only the very first character may match.
        if self.first_byte:
            self.matched_leading = ch == "\n"
        self.first_byte = False
        return self.matched_leading

    def matching_len(self) -> int:
        if self.spec[0] == "marker":
            return self.matched
        if self.spec[0] == "newlines_marker":
            return self.matched + self.newline_count
        return 1 if self.matched_leading else 0


@dataclass
class _MatchBranch:
    state: _MatchState
    next_stage: tuple
    action: tuple


@dataclass
class _ActionSegment:
    action: tuple
    length: int


class _State:
    def __init__(self, stage: tuple, options: ParsingOptions) -> None:
        self.stage = stage
        self.branches: list[_MatchBranch] = []
        self.action_on_unmatched: tuple = CONTENT
        self.buffered_len = 0

        dsml = options.special_tokens.token(SpecialToken.Dsml)
        dsml_open = (("<", False), (dsml, True))
        dsml_close = (("</", False), (dsml, True))
        tool_calls_close = (
            _pattern((("</", False), (dsml, True), ("tool_calls>", False))),
            _pattern((("</", False), (dsml, True), (" calls>", False))),
        )
        thinking_end = _pattern(((options.special_tokens.token(
            SpecialToken.ThinkingEnd), True),))

        def add_branch(pattern: Pattern, next_stage: tuple, action: tuple,
                       spec: tuple[str, Any] = ("marker", None)) -> None:
            self.branches.append(_MatchBranch(
                _MatchState(spec, pattern, _kmp_table(pattern)), next_stage, action))

        def add_literal(text: str, next_stage: tuple, action: tuple) -> None:
            add_branch(_plain_pattern(text), next_stage, action)

        def add_segmented(segments: Sequence[tuple[str, bool]], next_stage: tuple,
                          action: tuple) -> None:
            add_branch(_pattern(segments), next_stage, action)

        def add_tool_calls_open() -> None:
            add_branch(_pattern(dsml_open), ("tool_calls",), SKIP,
                       ("newlines_marker", None))

        child_plain_content = ("content", False)

        if stage[0] == "content":
            strips = bool(stage[1])
            if options.parse_json_output:
                add_literal("```json\n", ("json",), SKIP)
                add_literal("```\n", ("json",), SKIP)
                add_literal("{", ("json",), label_action("{"))
                add_literal("[", ("json",), label_action("["))
            else:
                for stop in options.stop_sequences:
                    add_literal(stop, ("finished",), STOP_SEQUENCE)
            if options.parse_tool_calls:
                add_tool_calls_open()
            if strips:
                add_branch((), ("content", True), SKIP, ("leading_newline", None))
            add_segmented(((options.special_tokens.token(SpecialToken.ThinkingEnd), True),),
                          child_plain_content, SKIP_INVALID_EXTRA)
            self.action_on_unmatched = TO_SPACE if options.parse_json_output else CONTENT
        elif stage[0] == "json":
            for stop in options.stop_sequences:
                add_literal(stop, ("finished",), STOP_SEQUENCE)
            add_literal("\n```", ("after_json",), SKIP)
            self.action_on_unmatched = CONTENT
        elif stage[0] == "after_json":
            if options.parse_tool_calls:
                add_tool_calls_open()
            self.action_on_unmatched = TO_SPACE
        elif stage[0] == "tool_calls":
            add_literal('invoke name="', ("tool_name",), TOOL_CALL_BEGIN)
            for pattern in tool_calls_close:
                add_branch(pattern, ("finished",), SKIP)
            self.action_on_unmatched = SKIP
        elif stage[0] == "tool_name":
            add_literal('"', ("tool_call_arguments", True), TOOL_NAME_END)
            self.action_on_unmatched = TOOL_NAME
        elif stage[0] == "tool_call_arguments":
            is_first = bool(stage[1])
            add_literal(
                "parameter name=", ("tool_call_argument_name",),
                label_args("object_open" if is_first else "argument_separator"))
            add_segmented(
                dsml_close, ("tool_calls",),
                tool_args_end("{}" if is_first else "}"))
            self.action_on_unmatched = SKIP
        elif stage[0] == "tool_call_argument_name":
            add_literal(" ", ("tool_call_argument_string_attribute",),
                        label_args("key_value_separator"))
            self.action_on_unmatched = tool_args_text(False)
        elif stage[0] == "tool_call_argument_string_attribute":
            add_literal('true">', ("tool_call_argument_value", True),
                        label_args("string_open"))
            add_literal('false">', ("tool_call_argument_value", False), SKIP)
            self.action_on_unmatched = SKIP
        elif stage[0] == "tool_call_argument_value":
            is_string = bool(stage[1])
            add_segmented(
                dsml_close, ("tool_call_arguments", False),
                label_args("string_close") if is_string else SKIP)
            self.action_on_unmatched = tool_args_text(is_string)
        elif stage[0] == "reasoning":
            strips = bool(stage[1])
            if options.parse_tool_calls:
                add_tool_calls_open()
            if strips:
                add_branch((), ("reasoning", strips), SKIP, ("leading_newline", None))
            add_branch(thinking_end, child_plain_content, SKIP,
                       ("newlines_marker", None))
            self.action_on_unmatched = REASONING
        elif stage[0] == "finished":
            self.action_on_unmatched = SKIP_INVALID_AFTER


class OutputParser:
    """Incrementally recognize reasoning, tool calls, JSON and stop sequences."""

    def __init__(self, options: ParsingOptions) -> None:
        self.options = options._copy()
        self.options.stop_sequences = [seq for seq in self.options.stop_sequences if seq]
        if self.options.starts_in_tool_calls:
            stage: tuple = ("tool_calls",)
        elif self.options.thinking_initial_stage is not None:
            initial = self.options.thinking_initial_stage
            if initial is ThinkingInitialStage.ReasoningStart:
                stage = ("reasoning", True)
            elif initial is ThinkingInitialStage.ReasoningContinuation:
                stage = ("reasoning", False)
            else:
                stage = ("content", False)
        else:
            stage = ("content", True)
        self.state = _State(stage, self.options)

    def feed(self, content: str, kind: Any = None) -> list[_ActionSegment]:
        if kind is None:
            kind = _ChunkKind.Text
        actions: list[_ActionSegment] = []
        for ch in content:
            self.state.buffered_len += 1
            matched_branch = None
            for branch in self.state.branches:
                if branch.state.feed(ch, kind):
                    matched_branch = branch
                    break
            if matched_branch is not None:
                matching_len = matched_branch.state.matching_len()
                if matching_len < self.state.buffered_len:
                    actions.append(_ActionSegment(
                        self.state.action_on_unmatched,
                        self.state.buffered_len - matching_len))
                if matching_len > 0:
                    actions.append(_ActionSegment(matched_branch.action, matching_len))
                self.state = _State(matched_branch.next_stage, self.options)
        matching_len = max((branch.state.matching_len()
                            for branch in self.state.branches), default=0)
        if matching_len < self.state.buffered_len:
            actions.append(_ActionSegment(
                self.state.action_on_unmatched,
                self.state.buffered_len - matching_len))
            self.state.buffered_len = matching_len
        return actions

    def finish(self) -> list[_ActionSegment]:
        actions: list[_ActionSegment] = []
        if self.state.buffered_len > 0:
            actions.append(_ActionSegment(
                self.state.action_on_unmatched, self.state.buffered_len))
        return actions


# --------------------------------------------------------------------------- #
# Token decoding and stream processing
# --------------------------------------------------------------------------- #
def _byte_level_map() -> dict[str, int]:
    bs = (list(range(ord("!"), ord("~") + 1))
          + list(range(ord("¡"), ord("¬") + 1))
          + list(range(ord("®"), ord("ÿ") + 1)))
    cs = list(bs)
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


_BYTE_LEVEL_CHARS = _byte_level_map()


def _byte_level_decode(vocab_token: str) -> tuple[bytes, str]:
    if all(ch in _BYTE_LEVEL_CHARS for ch in vocab_token):
        data = bytes(_BYTE_LEVEL_CHARS[ch] for ch in vocab_token)
        try:
            return data, data.decode("utf-8")
        except UnicodeDecodeError:
            return data, "".join(f"\\x{byte:02x}" for byte in data)
    data = vocab_token.encode("utf-8")
    return data, vocab_token


@dataclass
class _DecodedText:
    content: str
    token_count: int
    logprobs: tuple[TokenLogprob, ...] | None
    is_special_token: bool


def _token_logprobs(tokenizer: Any, ids: list[int],
                    logprobs: list[tuple[float, list[tuple[int, float]]]]
                    ) -> tuple[TokenLogprob, ...]:
    result = []
    for token_id, (logprob, alternatives) in zip(ids, logprobs):
        vocab = tokenizer.id_to_token(token_id) if hasattr(tokenizer, "id_to_token") else None
        data, text = _byte_level_decode(vocab or "")
        tops = []
        for top_id, top_logprob in alternatives:
            top_vocab = (tokenizer.id_to_token(top_id)
                         if hasattr(tokenizer, "id_to_token") else None)
            top_data, top_text = _byte_level_decode(top_vocab or "")
            tops.append(TopLogprob(top_text, float(top_logprob), top_data))
        result.append(TokenLogprob(text, float(logprob), data, tops))
    return tuple(result)


class _StreamDecoder:
    def __init__(self, tokenizer: Any) -> None:
        self.tokenizer = tokenizer
        self.ids: list[int] = []
        self.logprobs: list[tuple[float, list[tuple[int, float]]]] | None = []

    def _is_special(self, token_id: int) -> bool:
        checker = getattr(self.tokenizer, "is_special_token", None)
        return bool(checker(token_id)) if callable(checker) else False

    def _decode_ids(self, ids: list[int], skip_special_tokens: bool) -> str:
        decoder = getattr(self.tokenizer, "decode_ids", None)
        if callable(decoder):
            return decoder(ids, skip_special_tokens)
        decoder = getattr(self.tokenizer, "decode", None)
        if callable(decoder):
            return decoder(ids, skip_special_tokens)
        raise RuntimeError("tokenizer does not provide decoding")

    def count_tokens(self, text: str) -> int | None:
        counter = getattr(self.tokenizer, "count_tokens", None)
        if not callable(counter):
            return None
        return counter(text)

    def decode_incrementally(
            self, token_ids: Sequence[int],
            logprobs: Sequence[tuple[float, list[tuple[int, float]]]] | None
    ) -> list[_DecodedText]:
        if logprobs is not None and len(logprobs) != len(token_ids):
            raise RuntimeError(
                "invalid log probabilities: "
                f"{len(logprobs)} log probabilities for {len(token_ids)} token IDs")
        logprob_iter = iter(logprobs) if logprobs is not None else None
        pieces: list[_DecodedText] = []
        for token_id in token_ids:
            logprob = next(logprob_iter) if logprob_iter is not None else None
            if self._is_special(token_id):
                self._flush(True, False, pieces)
                self._push_id(token_id, logprob)
                self._flush(True, True, pieces)
            else:
                self._push_id(token_id, logprob)
        self._flush(False, False, pieces)
        return pieces

    def _push_id(self, token_id: int,
                 logprob: tuple[float, list[tuple[int, float]]] | None) -> None:
        self.ids.append(token_id)
        if self.logprobs is not None and logprob is not None:
            self.logprobs.append(logprob)
        else:
            self.logprobs = None

    def _flush(self, force: bool, is_special: bool,
               pieces: list[_DecodedText]) -> None:
        if not self.ids:
            return
        try:
            content = self._decode_ids(self.ids, False)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"failed to decode token IDs: {exc}") from exc
        if not content or (not force and content.endswith("\ufffd")):
            return
        ids = list(self.ids)
        self.ids.clear()
        raw_logprobs = self.logprobs
        self.logprobs = []
        logprobs_out = None
        if raw_logprobs:
            logprobs_out = _token_logprobs(self.tokenizer, ids, raw_logprobs)
        pieces.append(_DecodedText(content, len(ids), logprobs_out, is_special))


@dataclass
class _BufferedChunk:
    content: str
    logprobs: tuple[TokenLogprob, ...] | None


@dataclass
class _OutputPiece:
    content: str
    token_count: int
    logprobs: tuple[TokenLogprob, ...] | None
    kind: _ChunkKind


def escape_json_string(content: str) -> str:
    escaped = json.dumps(content, ensure_ascii=False)
    return escaped[1:-1] if len(escaped) > 2 else ""


class _PendingOutput:
    def __init__(self) -> None:
        self.chunks: list[_BufferedChunk] = []
        self.pending_segment: _ActionSegment | None = None
        self.tool_name_buffer = ""
        self.previous_piece_action: tuple = SKIP
        self.stop_sequence: str | None = None
        self.has_tool_calls = False
        self.reasoning_content = ""
        self._chunk_offset = 0

    def push(self, content: str, logprobs: tuple[TokenLogprob, ...] | None) -> None:
        if content:
            self.chunks.append(_BufferedChunk(content, logprobs))

    def take_stop_sequence(self) -> str | None:
        value = self.stop_sequence
        self.stop_sequence = None
        return value

    def _consume_front(self, length: int) -> tuple[str, tuple[TokenLogprob, ...] | None] | None:
        if not self.chunks:
            return None
        front = self.chunks[0]
        if length >= len(front.content):
            self.chunks.pop(0)
            return front.content, front.logprobs
        piece = front.content[:length]
        front.content = front.content[length:]
        return piece, front.logprobs

    def _take_piece(self, segment: _ActionSegment) -> OutputChunk | None:
        consumed = self._consume_front(segment.length)
        if consumed is None:
            return None
        piece, logprobs = consumed
        is_first = self.previous_piece_action != segment.action
        self.previous_piece_action = segment.action
        action = segment.action
        kind = action[0]
        if kind == "content":
            return OutputChunk("content", content=piece, logprobs=logprobs)
        if kind == "reasoning":
            self.reasoning_content += piece
            return OutputChunk("reasoning", content=piece, logprobs=logprobs)
        if kind == "to_space":
            return OutputChunk("content", content=" ", logprobs=logprobs)
        if kind in ("skip", "skip_invalid"):
            return None
        if kind == "stop_sequence":
            self.stop_sequence = (self.stop_sequence or "") + piece
            return None
        if kind == "tool_call_begin":
            return OutputChunk("tool_call_begin") if is_first else None
        if kind == "tool_name":
            self.tool_name_buffer += piece
            return None
        if kind == "tool_name_end":
            if not is_first:
                return None
            self.has_tool_calls = True
            name = self.tool_name_buffer
            self.tool_name_buffer = ""
            return OutputChunk("tool_call_named", tool_name=name)
        if kind == "label_tool_call_arguments":
            if not is_first:
                return None
            return OutputChunk("tool_call_arguments_delta",
                               content=_ARGUMENT_LABELS[action[1]])
        if kind == "tool_call_arguments_text":
            rendered = escape_json_string(piece) if action[1] else piece
            return OutputChunk("tool_call_arguments_delta", content=rendered)
        if kind == "tool_call_arguments_end":
            if not is_first:
                return None
            return OutputChunk("tool_call_arguments_delta", content=action[1])
        if kind == "label":
            if not is_first:
                return None
            return OutputChunk("content", content=action[1], logprobs=logprobs)
        return None

    def _apply_whole_chunks(self, segment: _ActionSegment,
                            outputs: list[OutputChunk]) -> None:
        while self.chunks and len(self.chunks[0].content) <= segment.length:
            front_len = len(self.chunks[0].content)
            chunk = self._take_piece(_ActionSegment(segment.action, front_len))
            if chunk is not None:
                outputs.append(chunk)
            segment.length -= front_len

    def apply_actions(self, actions: Iterable[_ActionSegment]) -> list[OutputChunk]:
        outputs: list[OutputChunk] = []
        pending = self.pending_segment
        for segment in actions:
            if pending is not None:
                if segment.action == pending.action:
                    pending.length += segment.length
                else:
                    self._apply_whole_chunks(pending, outputs)
                    if pending.length > 0:
                        chunk = self._take_piece(pending)
                        if chunk is not None:
                            outputs.append(chunk)
                    pending = segment
            else:
                pending = segment
        if pending is not None:
            self._apply_whole_chunks(pending, outputs)
        self.pending_segment = pending
        return outputs


class StreamProcessor:
    """Parse inference chunks and emit protocol response chunks."""

    def __init__(self, generator: Any, options: Any,
                 tokenizer: Any = None) -> None:
        if not isinstance(options, ParsingOptions):
            raise TypeError("options must be a ParsingOptions")
        if not callable(getattr(generator, "generate", None)) or not hasattr(
                generator, "_protocol_kind"):
            raise TypeError("expected a protocol chunk generator")
        if tokenizer is not None:
            if not (callable(getattr(tokenizer, "decode_ids", None))
                    or callable(getattr(tokenizer, "decode", None))):
                raise TypeError("tokenizer must provide decode_ids/decode")
        self._generator = generator
        self._options = options._copy()
        self._decoder = _StreamDecoder(tokenizer) if tokenizer is not None else None
        self._parser = OutputParser(self._options)
        self._pending = _PendingOutput()
        self._started = False
        self._finished = False
        self._closed = False
        self._prompt_usage = PromptUsage()
        self._completion_usage = CompletionUsage()
        self._backend_finish_reason: InferenceFinishReason | None = None
        self._had_tool_calls_at_finish = False
        self._stop_sequence: str | None = None
        self._thinking_mode = self._options.thinking_initial_stage is not None

    @property
    def finished(self) -> bool:
        return self._finished and not self._closed

    def close(self) -> None:
        self._closed = True
        self._generator = None

    def _generate(self, output: OutputChunk) -> list[Any]:
        if self._generator is None:
            return []
        return self._generator.generate(output)

    def _start(self, system_fingerprint: str | None = None) -> list[Any]:
        if self._started:
            return []
        self._started = True
        return self._generate(OutputChunk(
            "start", system_fingerprint=system_fingerprint,
            prompt_usage=self._prompt_usage))

    def push(self, chunk: InferenceChunk) -> list[Any]:
        if self._closed:
            raise RuntimeError("stream processor is closed")
        if self._finished:
            raise RuntimeError("stream processor has finished")
        if not isinstance(chunk, InferenceChunk):
            raise TypeError("chunk must be an InferenceChunk")
        outputs: list[Any] = []
        if chunk.kind == "ready":
            self._prompt_usage = chunk.prompt_usage or PromptUsage()
            outputs.extend(self._start(chunk.system_fingerprint))
            return outputs
        if chunk.kind == "finish":
            if not self._started:
                outputs.extend(self._start())
            self._backend_finish_reason = chunk.finish_reason
            self._had_tool_calls_at_finish = self._pending.has_tool_calls
            return outputs + self._finish_stream()
        pieces: list[_OutputPiece] = []
        if chunk.kind == "text":
            pieces.append(_OutputPiece(chunk.content or "", chunk.token_count or 0,
                                       None, _ChunkKind.Text))
        elif chunk.kind == "tokens":
            if self._decoder is None:
                self._closed = True
                raise RuntimeError("token chunk received without a tokenizer")
            try:
                decoded = self._decoder.decode_incrementally(
                    chunk.token_ids or [], chunk._fields.get("logprobs"))
            except RuntimeError:
                self._closed = True
                raise
            for piece in decoded:
                pieces.append(_OutputPiece(
                    piece.content, piece.token_count, piece.logprobs,
                    _ChunkKind.SpecialToken if piece.is_special_token
                    else _ChunkKind.PlainTokens))
        if not pieces:
            return outputs
        outputs.extend(self._start())
        try:
            for piece in pieces:
                self._completion_usage.completion_tokens += piece.token_count
                actions = self._parser.feed(piece.content, piece.kind)
                self._pending.push(piece.content, piece.logprobs)
                parsed = self._pending.apply_actions(actions)
                for output in parsed:
                    outputs.extend(self._generate(output))
                stop = self._pending.take_stop_sequence()
                if stop is not None:
                    self._stop_sequence = stop
                    break
        except RuntimeError:
            self._closed = True
            raise
        if self._stop_sequence is not None:
            outputs.extend(self._finish_stream())
        return outputs

    def finish(self) -> list[Any]:
        if self._closed:
            raise RuntimeError("stream processor is closed")
        if self._finished:
            return []
        return self._finish_stream()

    def _finish_stream(self) -> list[Any]:
        outputs: list[Any] = []
        if not self._started:
            outputs.extend(self._start())
        actions = self._parser.finish()
        for output in self._pending.apply_actions(actions):
            outputs.extend(self._generate(output))
        if self._stop_sequence is not None:
            finish_reason = FinishReason.StopSequence
            stop_sequence = self._stop_sequence
        else:
            stop_sequence = None
            if self._backend_finish_reason is InferenceFinishReason.Stop:
                finish_reason = (FinishReason.ToolCalls
                                 if self._had_tool_calls_at_finish else FinishReason.Stop)
            elif self._backend_finish_reason is InferenceFinishReason.Length:
                finish_reason = FinishReason.Length
            elif self._backend_finish_reason is InferenceFinishReason.ContentFilter:
                finish_reason = FinishReason.ContentFilter
            else:
                finish_reason = FinishReason.EndOfStream
        if self._thinking_mode:
            self._completion_usage.reasoning_tokens = (
                self._decoder.count_tokens(self._pending.reasoning_content)
                if self._decoder is not None else None)
        finish = OutputChunk(
            "finish", finish_reason=finish_reason, stop_sequence=stop_sequence,
            completion_usage=CompletionUsage(
                self._completion_usage.completion_tokens,
                self._completion_usage.reasoning_tokens),
            prompt_usage=self._prompt_usage)
        outputs.extend(self._generate(finish))
        self._finished = True
        self._generator = None
        return outputs


__all__ = [
    "CompletionUsage", "FinishReason", "InferenceChunk", "InferenceFinishReason",
    "OutputChunk", "OutputParser", "ParsingOptions", "PromptUsage", "StreamProcessor",
    "ThinkingInitialStage", "TokenLogprob", "TopLogprob",
]
