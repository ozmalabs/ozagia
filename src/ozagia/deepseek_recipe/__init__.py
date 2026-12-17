"""Pure-Python DeepSeek V4 / V4.1 protocol and prompt toolkit in Ozagia.

A standard-library port of the public ``deepseek-recipe`` Python API:
protocol request conversion (Chat Completions, Messages, Responses), DeepSeek
V4 and V4.1 prompt rendering, explicit special-token tracking, optional
byte-level BPE tokenization, incremental streaming output parsing into protocol
responses, and image validation/token accounting.

The caller supplies model inference, tool execution and HTTP transport.  Core
operations do no network I/O; external image URLs are fetched only through an
explicit :class:`ImageResolver`.
"""
from __future__ import annotations

from .core import (
    AssistantMessage,
    BytesImageSource,
    CalcResizeError,
    Conversation,
    ConversionError,
    ConversionOptions,
    DataUrlImageSource,
    IMAGE_SPECIAL_TOKEN_ID,
    ImageError,
    ImageSource,
    InferenceOptions,
    LatestReminderMessage,
    Message,
    ModelVersion,
    OutputConstraint,
    Prompt,
    ReasoningContentBehavior,
    RenderedPrompt,
    SpecialToken,
    SpecialTokens,
    SystemMessage,
    ToolCall,
    ToolDefinition,
    ToolMessage,
    UrlImageSource,
    UserMessage,
    WebSearchBehavior,
)
from .encoding import DeepseekV4Encoding, DeepseekV41Encoding
from .images import (
    ImageInfo,
    ImageQuota,
    ImageResolver,
    ImageTokenSpec,
    MultiModalData,
    OpenCvImagePreprocessor,
    PreprocessOptions,
    ReqwestImageFetcher,
)
from .request import (
    ChatCompletionRequest,
    ConversationRequest,
    MessagesRequest,
    ResponseOptions,
    ResponsesRequest,
)
from .responses import (
    ChatCompletionChunk,
    ChatCompletionChunkGenerator,
    ChatCompletionResponse,
    MessagesChunkGenerator,
    MessagesResponse,
    MessagesStreamEvent,
    ResponsesChunkGenerator,
    ResponsesEcho,
    ResponsesResponse,
    ResponsesStreamEvent,
)
from .stream import (
    CompletionUsage,
    FinishReason,
    InferenceChunk,
    InferenceFinishReason,
    OutputChunk,
    ParsingOptions,
    PromptUsage,
    StreamProcessor,
    ThinkingInitialStage,
    TokenLogprob,
    TopLogprob,
)
from .tokenizer import PromptTokenizer, Tokenizer

__version__ = "0.2.0"

__all__ = [
    "AssistantMessage", "BytesImageSource", "CalcResizeError",
    "ChatCompletionChunk", "ChatCompletionChunkGenerator",
    "ChatCompletionRequest", "ChatCompletionResponse", "CompletionUsage",
    "Conversation", "ConversationRequest", "ConversionError",
    "ConversionOptions", "DataUrlImageSource", "DeepseekV4Encoding",
    "DeepseekV41Encoding", "FinishReason", "IMAGE_SPECIAL_TOKEN_ID", "ImageError",
    "ImageInfo", "ImageQuota", "ImageResolver", "ImageSource", "ImageTokenSpec",
    "InferenceChunk", "InferenceFinishReason", "InferenceOptions",
    "LatestReminderMessage", "Message", "MessagesChunkGenerator", "MessagesRequest",
    "MessagesResponse", "MessagesStreamEvent", "ModelVersion", "MultiModalData",
    "OpenCvImagePreprocessor", "OutputChunk", "OutputConstraint", "ParsingOptions",
    "PreprocessOptions", "Prompt", "PromptTokenizer", "PromptUsage",
    "ReasoningContentBehavior", "RenderedPrompt", "ReqwestImageFetcher",
    "ResponseOptions", "ResponsesChunkGenerator", "ResponsesEcho",
    "ResponsesRequest", "ResponsesResponse", "ResponsesStreamEvent",
    "SpecialToken", "SpecialTokens", "StreamProcessor", "SystemMessage",
    "ThinkingInitialStage", "TokenLogprob", "ToolCall", "ToolDefinition",
    "ToolMessage", "TopLogprob", "Tokenizer", "UrlImageSource", "UserMessage",
    "WebSearchBehavior", "__version__",
]
