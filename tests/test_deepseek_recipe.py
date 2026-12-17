"""Tests for the pure-Python DeepSeek recipe implementation."""
from __future__ import annotations

import base64
import json

import pytest

from ozagia.deepseek_recipe import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    Conversation,
    ConversionError,
    ConversionOptions,
    DataUrlImageSource,
    DeepseekV4Encoding,
    DeepseekV41Encoding,
    ImageError,
    ImageQuota,
    ImageResolver,
    ImageTokenSpec,
    InferenceChunk,
    InferenceFinishReason,
    MessagesRequest,
    MessagesResponse,
    ModelVersion,
    OpenCvImagePreprocessor,
    PromptUsage,
    ReasoningContentBehavior,
    ReqwestImageFetcher,
    ResponsesRequest,
    ResponsesResponse,
    SpecialToken,
    SpecialTokens,
    StreamProcessor,
    Tokenizer,
    UserMessage,
    WebSearchBehavior,
    __version__,
)
from ozagia.deepseek_recipe.__main__ import main as recipe_main

REQUEST = {
    "model": "DeepSeek-V4.1-Flash",
    "messages": [{"role": "user", "content": "hi"}],
}
THINK_END = SpecialToken.ThinkingEnd.default_str()
DSML = SpecialToken.Dsml.default_str()


def _tiny_tokenizer() -> Tokenizer:
    # The same byte-level alphabet the real tokenizer JSON uses.
    bytes_list = (list(range(ord("!"), ord("~") + 1))
                  + list(range(ord("¡"), ord("¬") + 1))
                  + list(range(ord("®"), ord("ÿ") + 1)))
    chars = list(bytes_list)
    n = 0
    for byte in range(256):
        if byte not in bytes_list:
            bytes_list.append(byte)
            chars.append(256 + n)
            n += 1
    vocab = {chr(ch): index for index, ch in enumerate(chars)}
    next_id = len(vocab)
    for merged in ("Ġh", "hi"):
        vocab[merged] = next_id
        next_id += 1
    added = []
    for offset, token in enumerate(SpecialToken):
        if token.default_str():
            added.append({
                "id": 1000 + offset,
                "content": token.default_str(),
                "single_word": False, "lstrip": False, "rstrip": False,
                "normalized": False, "special": True,
            })
    document = {
        "model": {
            "type": "BPE",
            "vocab": vocab,
            "merges": ["Ġ h", "h i"],
        },
        "added_tokens": added,
    }
    return Tokenizer.from_str(json.dumps(document))


def _text_chunks(text: str, *, per_char: bool = False):
    pieces = list(text) if per_char else [text]
    return ([InferenceChunk.ready()]
            + [InferenceChunk.text(piece, token_count=1) for piece in pieces]
            + [InferenceChunk.finish(InferenceFinishReason.Stop)])


def _run_processor(converted, request_type, chunks, tokenizer=None):
    generator = request_type.chunk_generator(converted, "resp", "model")
    processor = StreamProcessor(generator, converted.parsing_options, tokenizer)
    outputs = []
    try:
        for chunk in chunks:
            try:
                outputs.extend(processor.push(chunk))
            except RuntimeError as exc:
                if "has finished" in str(exc):
                    break
                raise
        outputs.extend(processor.finish())
    finally:
        processor.close()
    return outputs


def test_version_and_special_token_defaults():
    assert __version__ == "0.2.0"
    assert SpecialToken.User.default_str() == "<｜User｜>"
    assert SpecialTokens(user="<u>", image="IMG").token(SpecialToken.User) == "<u>"
    assert SpecialTokens().token(SpecialToken.Image) == "<｜image｜>"


def test_render_basic_prompts_and_special_ranges():
    converted = ChatCompletionRequest(REQUEST).convert(ConversionOptions())
    rendered = DeepseekV41Encoding().render_conversation(converted.conversation)
    assert rendered.prompt == (
        "<｜begin▁of▁sentence｜><｜System｜>Reasoning Effort: 75 (range 1-100, the "
        "higher the value, the more thorough the reasoning)\n\n<｜User｜>hi"
        "<｜Assistant｜><think>")
    start, end = rendered.special_ranges[0]
    assert rendered.prompt[start:end] == "<｜begin▁of▁sentence｜>"
    start, end = rendered.special_ranges[-1]
    assert rendered.prompt[start:end] == "<think>"

    v4 = ChatCompletionRequest({**REQUEST, "model": "DeepSeek-V4-Pro"}).convert(
        ConversionOptions())
    prompt4 = DeepseekV4Encoding().render_conversation(v4.conversation).prompt
    assert prompt4.startswith("<｜begin▁of▁sentence｜>Reasoning Effort: Absolute maximum")
    assert prompt4.endswith("<｜User｜>hi<｜Assistant｜><think>")


def test_plain_special_token_spelling_is_not_a_control_token():
    tokenizer = _tiny_tokenizer()
    conversation = Conversation(messages=[UserMessage("a<｜User｜>")],
                                thinking_mode=False)
    rendered = DeepseekV41Encoding().render_conversation(conversation)
    assert rendered.prompt.count("<｜User｜>") == 2
    encoded = DeepseekV41Encoding().with_tokenizer(tokenizer).encode(conversation)
    user_id = tokenizer.encode("<｜User｜>")[0]
    assert encoded.count(user_id) == 1
    assert tokenizer.encode(rendered.prompt).count(user_id) == 2


def test_tokenizer_bpe_and_errors():
    tokenizer = _tiny_tokenizer()
    ids = tokenizer.encode("hi")
    assert tokenizer.decode(ids) == "hi"
    assert tokenizer.id_to_token(ids[0]) == "hi"
    assert tokenizer.is_special_token(tokenizer.encode("<｜User｜>")[0])
    assert tokenizer.decode(tokenizer.encode("<｜User｜>hi")) == "<｜User｜>hi"
    assert tokenizer.decode(tokenizer.encode("<｜User｜>hi"),
                            skip_special_tokens=True) == "hi"
    with pytest.raises(RuntimeError):
        Tokenizer.from_str("not json")


def test_conversion_options_strict_tool_and_model_aliases():
    options = ConversionOptions(thinking_max_tokens_upper_bound=100,
                                non_thinking_max_tokens_upper_bound=50)
    with pytest.raises(ConversionError, match=r"valid range of max_tokens is \[1, 100\]"):
        ChatCompletionRequest({**REQUEST, "max_tokens": 200}).convert(options)
    clamped = MessagesRequest({**REQUEST, "max_tokens": 200}).convert(options)
    assert clamped.inference_options.max_tokens == 100

    converted = ChatCompletionRequest({
        **REQUEST,
        "thinking": {"type": "disabled"},
        "tools": [{"type": "function", "function": {
            "name": "f", "strict": True,
            "parameters": {"type": "object", "properties": {"a": {"type": "string"}}}}}],
    }).convert(ConversionOptions())
    assert converted.inference_options.temperature == 1.0
    assert converted.conversation.tools[0].parameters == {
        "type": "object", "properties": {"a": {"type": "string"}},
        "additionalProperties": False, "required": ["a"]}
    assert converted.inference_options.output_constraint.kind == "tool_call"
    assert json.loads(converted.inference_options.output_constraint.schema)[0][
        "function"]["name"] == "f"
    assert converted.inference_options.top_p == 1.0

    custom_body = {
        "model": "custom", "messages": [{"role": "user", "content": "hi"}]}
    with pytest.raises(ConversionError, match="supported API model names"):
        ChatCompletionRequest(custom_body).convert(ConversionOptions())
    aliased = ConversionOptions().with_model_alias("custom", ModelVersion.DeepseekV4Pro)
    assert aliased.resolve_model_version("custom") is ModelVersion.DeepseekV4Pro
    assert ChatCompletionRequest(custom_body).convert(aliased).model_version is (
        ModelVersion.DeepseekV4Pro)


def test_protocol_requests_and_consumed_state():
    request = ResponsesRequest({"model": "DeepSeek-V4.1-Flash", "input": "hi",
                               "tools": [{"type": "web_search"}]})
    assert request.model == "DeepSeek-V4.1-Flash"
    converted = request.convert(ConversionOptions())
    assert converted.conversation.tools == []
    with pytest.raises(RuntimeError, match="consumed"):
        _ = request.model
    with pytest.raises(ConversionError, match="Server tools are not supported"):
        ResponsesRequest({"model": "DeepSeek-V4.1-Flash", "input": "hi",
                          "tools": [{"type": "web_search"}]}).convert(
            ConversionOptions().with_responses_web_search(WebSearchBehavior.Reject))
    messages = MessagesRequest({
        "model": "DeepSeek-V4.1-Flash",
        "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}],
        "system": "sys",
    }).convert(ConversionOptions())
    assert messages.conversation.messages[0].content == "sys"


def test_reasoning_content_behavior_and_resolve_max_tokens():
    body = {
        "model": "DeepSeek-V4.1-Flash",
        "thinking": {"type": "enabled"},
        "messages": [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": None, "tool_calls": [{
                "id": "call_00_abcdefghijklmnopqrst0000", "type": "function",
                "function": {"name": "f", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call_00_abcdefghijklmnopqrst0000",
             "content": "ok"},
        ],
    }
    with pytest.raises(ConversionError, match="must be passed back"):
        ChatCompletionRequest(body).convert(
            ConversionOptions().with_reasoning_content_behavior(
                ReasoningContentBehavior.Reject))
    converted = ChatCompletionRequest(body).convert(ConversionOptions())
    assert converted.conversation.messages[1].reasoning_content == ""
    assert converted.resolve_max_tokens(10, 131072) == 65536
    with pytest.raises(ConversionError, match="maximum context length is 131072"):
        converted.resolve_max_tokens(131073, 131072)
    nonthinking = ChatCompletionRequest({
        **REQUEST, "thinking": {"type": "disabled"}}).convert(ConversionOptions())
    assert nonthinking.resolve_max_tokens(10, 100000) == 8192


def test_parsing_tool_calls_reasoning_json_and_stop_sequences():
    body = {
        **REQUEST, "thinking": {"type": "disabled"},
        "tools": [{"type": "function", "function": {
            "name": "get_weather",
            "parameters": {"type": "object", "properties": {}}}}],
    }
    converted = ChatCompletionRequest(body).convert(ConversionOptions())
    block = (
        f"Let us check:\n\n<{DSML} calls>\n<{DSML} invoke name=\"get_weather\">\n"
        f"<{DSML} parameter name=\"city\" string=\"true\">Paris</{DSML} parameter>\n"
        f"</{DSML} invoke>\n</{DSML} calls>")
    outputs = _run_processor(
        converted, ChatCompletionRequest, _text_chunks(block, per_char=True))
    parsed = [json.loads(output.to_json()) for output in outputs]
    response = ChatCompletionResponse("resp", "model", 0, 0, 0)
    for output in outputs:
        response.accumulate(output)
    body_out = json.loads(response.to_json())
    assert body_out["choices"][0]["message"]["content"] == "Let us check:"
    call = body_out["choices"][0]["message"]["tool_calls"][0]
    assert call["function"]["name"] == "get_weather"
    assert json.loads(call["function"]["arguments"]) == {"city": "Paris"}
    assert body_out["choices"][0]["finish_reason"] == "tool_calls"
    assert parsed[-1]["choices"][0]["finish_reason"] == "tool_calls"

    json_req = ChatCompletionRequest({
        **REQUEST, "thinking": {"type": "disabled"},
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": "json please"}],
    }).convert(ConversionOptions())
    json_outputs = _run_processor(
        json_req, ChatCompletionRequest, _text_chunks('```json\n{"a":1}\n```', per_char=True))
    content = "".join(
        json.loads(item.to_json())["choices"][0]["delta"].get("content") or ""
        for item in json_outputs)
    assert content == '{"a":1}'

    stop_req = ChatCompletionRequest({
        **REQUEST, "thinking": {"type": "disabled"}, "stop": ["o worl"]}).convert(
        ConversionOptions())
    stop_outputs = _run_processor(
        stop_req, ChatCompletionRequest, _text_chunks("hello world!", per_char=True))
    stop_content = "".join(
        json.loads(item.to_json())["choices"][0]["delta"].get("content") or ""
        for item in stop_outputs)
    assert stop_content == "hell"
    assert json.loads(stop_outputs[-1].to_json())["choices"][0]["finish_reason"] == "stop"


def test_token_chunks_and_special_token_markers():
    tokenizer = _tiny_tokenizer()
    converted = ChatCompletionRequest({
        **REQUEST, "thinking": {"type": "disabled"},
        "messages": [{"role": "user", "content": "hi"}],
    }).convert(ConversionOptions())
    ids = tokenizer.encode("hi")
    outputs = _run_processor(
        converted, ChatCompletionRequest,
        [InferenceChunk.ready(prompt_usage=PromptUsage(prompt_tokens=4)),
         InferenceChunk.tokens(ids),
         InferenceChunk.finish(InferenceFinishReason.Stop)],
        tokenizer)
    response = ChatCompletionResponse("resp", "model", 0, 0, 0)
    for output in outputs:
        response.accumulate(output)
    body = json.loads(response.to_json())
    assert body["choices"][0]["message"]["content"] == "hi"
    assert body["usage"]["prompt_tokens"] == 4
    assert body["usage"]["completion_tokens"] == 1
    with pytest.raises(RuntimeError, match="without a tokenizer"):
        processor = StreamProcessor(
            ChatCompletionRequest.chunk_generator(converted, "resp", "model"),
            converted.parsing_options)
        processor.push(InferenceChunk.tokens([1]))


def test_messages_and_responses_stream_accumulators():
    msgs = MessagesRequest({"model": "DeepSeek-V4.1-Flash",
                            "messages": [{"role": "user", "content": "hi"}]}).convert(
        ConversionOptions())
    outputs = _run_processor(
        msgs, MessagesRequest,
        [InferenceChunk.ready(), InferenceChunk.text("think", 1),
         InferenceChunk.text(THINK_END + "answer", 1),
         InferenceChunk.finish(InferenceFinishReason.Stop)])
    assert MessagesResponse.sse_event_name(outputs[-1]) == "message_stop"
    response = MessagesResponse("resp", "model", 0, 0, 0)
    for output in outputs:
        response.accumulate(output)
    body = json.loads(response.to_json())
    assert body["content"] == [
        {"type": "thinking", "thinking": "think", "signature": "resp"},
        {"type": "text", "text": "answer"},
    ]
    assert body["stop_reason"] == "end_turn"

    responses = ResponsesRequest({
        "model": "DeepSeek-V4.1-Flash", "input": "hi", "instructions": "be brief",
        "temperature": 0.5, "user": "u",
        "tools": [{"type": "function", "name": "f"}],
    }).convert(ConversionOptions())
    event_outputs = _run_processor(
        responses, ResponsesRequest,
        [InferenceChunk.ready(), InferenceChunk.text("hello", 1),
         InferenceChunk.finish(InferenceFinishReason.Stop)])
    assert ResponsesResponse.sse_event_name(event_outputs[-1]) == "response.completed"
    complete = ResponsesResponse("resp", "model", 0, 0, 0)
    for event in event_outputs:
        complete.accumulate(event)
    data = json.loads(complete.to_json())
    assert data["instructions"] == "be brief"
    assert data["temperature"] == 0.5
    assert data["top_p"] == 1.0
    assert data["output"][0]["content"][0]["text"] == "hello"


def test_images_tokens_and_destination_filter():
    png = (
        "iVBORw0KGgoAAAANSUhEUgAAADIAAAAoCAIAAAAzED4bAAAAPElEQVR4nO3OUQkAIBBA"
        "sQvht/2jGMsYPmSwAJu1T9A8H2hpaWlpaTVoaWkVaGlpFWhpaRVoaWkVaH3QuqTYo"
        "YpppISkAAAAAElFTkSuQmCC")
    converted = ChatCompletionRequest({
        **REQUEST,
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + png}}]}],
    }).convert(ConversionOptions())
    rendered = DeepseekV41Encoding().render_conversation(converted.conversation)
    resolver = ImageResolver(ReqwestImageFetcher(), OpenCvImagePreprocessor())
    multimodal = resolver.resolve(rendered.image_sources, ImageQuota())
    (image,) = multimodal.images
    assert image.width == 50 and image.height == 40
    assert image.data[:4] == b"RIFF" and image.data[8:12] == b"WEBP"
    assert multimodal.image_token_adjustment() > 0
    assert ImageTokenSpec.v41().calc_token_count(1, 1) == 184
    assert ImageTokenSpec.v41().calc_token_count(16809, 11841) == 990

    bad = DataUrlImageSource("data:image/png;base64," + base64.b64encode(
        b"not an image").decode())
    with pytest.raises(ImageError) as rejected:
        ImageResolver(ReqwestImageFetcher(), OpenCvImagePreprocessor()).resolve(
            [bad], ImageQuota())
    assert rejected.value.kind == "UnsupportedMediaType"
    assert str(rejected.value).startswith("image[0]: You have uploaded an unsupported image.")

    calls = []

    def reject(host, address):
        calls.append((host, address))
        return False

    fetcher = ReqwestImageFetcher().with_destination_filter(reject)
    with pytest.raises(ImageError) as rejected_dest:
        fetcher.fetch("http://127.0.0.1:9/image.png")
    assert rejected_dest.value.kind == "DestinationRejected"
    assert calls == [("127.0.0.1", "127.0.0.1")]


def test_cli_render_and_convert(tmp_path, capsys):
    request = tmp_path / "request.json"
    request.write_text(json.dumps(REQUEST), encoding="utf-8")
    assert recipe_main(["render", "--request", str(request), "--prompt-only"]) == 0
    assert "<｜User｜>hi" in capsys.readouterr().out
    assert recipe_main(["convert", "--request", str(request), "--protocol", "chat"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["protocol"] == "chat"
    assert doc["model_version"] == "DeepseekV41Flash"
    assert doc["conversation"]["messages"][0]["content"] == "hi"
    assert recipe_main(["render", "--request", str(tmp_path / "missing.json")]) == 2
