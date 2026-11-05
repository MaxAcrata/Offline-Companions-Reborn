"""Stage 3: LLM-клиент (OpenAI-совместимый) для ответов «Мартина»."""

from martin_voice.llm.client import (
    ChatBackend,
    ChatReply,
    LlmError,
    OpenAiChatClient,
)

__all__ = ["ChatBackend", "ChatReply", "LlmError", "OpenAiChatClient"]
