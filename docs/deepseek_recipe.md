# DeepSeek protocol toolkit (`ozagia.deepseek_recipe`)

`src/ozagia/deepseek_recipe/` is a standard-library Python implementation of the
public API and behavior of
[`deepseek-ai/deepseek-recipe`](https://github.com/deepseek-ai/deepseek-recipe)
0.2.0. It converts Messages, Chat Completions and Responses requests into one
conversation representation, renders DeepSeek V4 and V4.1 prompts with explicit
special-token ranges, optionally encodes prompts into token IDs, and parses
model output into each protocol's streaming and complete responses.

It is a protocol and representation layer: the caller supplies model inference,
tool execution and HTTP transport. It does not import or call OpenCode, start a
daemon, or write to a target repository.

## Supported surface

- **Requests:** `ChatCompletionRequest`, `MessagesRequest`, `ResponsesRequest`
  and `ConversionOptions` with model-version aliases, thinking/reasoning-effort
  resolution, strict tool schema normalization, response formats, stop
  sequences, prefix continuation, deferred tools/namespaces/`apply_patch`, and
  image/audit validation.
- **Prompts:** `DeepseekV4Encoding` and `DeepseekV41Encoding` render the exact
  V4/V4.1 templates, including tools, DSML tool-call blocks, reasoning effort,
  JSON/schema response instructions, images and grounding special tokens.
  `RenderedPrompt.special_ranges` are Python string index ranges, matching the
  upstream Python binding. Special-token spellings in plain message text stay
  plain text.
- **Tokenization:** `Tokenizer` reads Hugging Face byte-level BPE
  `tokenizer.json` files (`from_file`, `from_str`, `from_pretrained`). It
  distinguishes explicit special tokens from plain text during prompt encoding,
  incrementally decodes token chunks, and reports byte-level log probabilities.
  `PromptTokenizer` is also an adapter for custom encoders.
- **Streaming:** `StreamProcessor` accepts `InferenceChunk` ready/text/tokens/
  finish chunks and produces Chat Completions chunks, Messages events or
  Responses events through the matching chunk generators. It recognizes
  reasoning content, DSML tool calls (`｜DSML｜ calls`/`tool_calls`,
  `invoke`, `parameter`), fenced and bare JSON output, stop sequences, and
  markers split across chunks. `ChatCompletionResponse`, `MessagesResponse` and
  `ResponsesResponse` accumulate chunks into complete responses.
- **Images:** `ImageResolver`, `ReqwestImageFetcher`, `OpenCvImagePreprocessor`,
  `ImageQuota` and `MultiModalData` validate/fetch image sources, implement the
  V4.1 14px/3x-downsample image token specification, and support an SSRF
  destination filter callback `(host, address) -> bool`. Pillow (the optional
  `image` extra) performs real resizing/WebP encoding when installed; without
  it the fallback validates dimensions and returns a WebP container header.

## Python use

```python
from ozagia.deepseek_recipe import (
    ChatCompletionRequest, ConversionOptions, DeepseekV41Encoding,
)

request = ChatCompletionRequest({
    "model": "DeepSeek-V4.1-Flash",
    "messages": [{"role": "user", "content": "Hello"}],
})
converted = request.convert(ConversionOptions())
rendered = DeepseekV41Encoding().render_conversation(converted.conversation)
print(rendered.prompt)
```

Streaming a backend answer:

```python
from ozagia.deepseek_recipe import (
    ChatCompletionRequest, ConversionOptions, InferenceChunk,
    InferenceFinishReason, StreamProcessor,
)

converted = request.convert(ConversionOptions())
generator = ChatCompletionRequest.chunk_generator(
    converted, "response-1", "DeepSeek-V4.1-Flash")
processor = StreamProcessor(generator, converted.parsing_options)
chunks = []
for chunk in (
    InferenceChunk.ready(),
    InferenceChunk.text("answer", token_count=1),
    InferenceChunk.finish(InferenceFinishReason.Stop),
):
    chunks.extend(processor.push(chunk))
chunks.extend(processor.finish())
processor.close()
```

## CLI

Inspect a request without calling a model:

```bash
python -m ozagia.deepseek_recipe render --request request.json
python -m ozagia.deepseek_recipe render --request request.json --prompt-only
python -m ozagia.deepseek_recipe convert --request request.json --protocol chat
```

`--request -` reads JSON from stdin. `--protocol auto|chat|messages|responses`
selects the adapter; `--model-version v4|v41` overrides the model-name mapping.

## Differences from the Rust bindings

- The Rust crates bind the Hugging Face `tokenizers` crate, OpenCV and reqwest.
  This port is standard-library only for the core. Tokenization covers the
  byte-level BPE tokenizer JSON used by DeepSeek; unusual tokenizer
  normalizers/pre-tokenizers are approximated. Image decoding understands
  PNG/JPEG/GIF/WebP headers; use Pillow for pixel-level resizing/WebP encoding.
- Tool-call IDs use a deterministic SHA-256-derived checksum of the same shape
  and length; conversion only relies on the `ET_` empty-thinking marker
  position, not the hash algorithm.
- `responses_echo`, chunk JSON shapes and accumulator behavior match the
  upstream Python bindings; JSON object key ordering can differ while remaining
  semantically identical.
- No network I/O happens during import, conversion, rendering or parsing.
  External image URLs are fetched only when `ImageResolver.resolve` is called
  with a URL source; without a destination filter, the fetcher connects to any
  address as upstream warns.

Tests: `tests/test_deepseek_recipe.py`.
