"""OpenAI-совместимый LLM-клиент (HTTP) для ответов MartinVoice.

Endpoint собирается в единственном месте `_endpoint()` [У3]:
`llm_base_url` — только корень сервера (валидируется в config),
итог: `{base}/v1/chat/completions`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

STAGE_CONFIG = "llm-config"
STAGE_REQUEST = "llm-request"
STAGE_RESPONSE = "llm-response"

PERSONA_FILENAME = "persona.md"

_LANG_RULE = (
    "Отвечай на языке пользователя (ru/en). Если язык непонятен — "
    "повтори язык входной фразы. Reply in the user's language."
)


class LlmError(Exception):
    """Ошибка LLM с указанием этапа: llm-config | llm-request | llm-response."""

    def __init__(self, stage: str, message: str) -> None:
        self.stage = stage
        super().__init__(f"[{stage}] {message}")


@dataclass(frozen=True)
class ChatReply:
    """Результат одного обращения к LLM."""

    text: str
    model: str
    processing_s: float


class ChatBackend(Protocol):
    """Интерфейс бэкенда чата (облачный сейчас, локальный — позже)."""

    def complete(self, user_text: str, language: str | None) -> ChatReply: ...


def default_persona_path() -> Path:
    return Path(__file__).resolve().parent / PERSONA_FILENAME


class OpenAiChatClient:
    """Клиент POST {base}/v1/chat/completions (Bearer, JSON, без stream)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        timeout_s: float,
        persona_path: Path | None = None,
        transport_factory: Callable[..., object] | None = None,
    ) -> None:
        self._base_url = (base_url or "").strip().rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._persona_path = persona_path or default_persona_path()
        self._transport_factory = transport_factory
        self._persona = self._load_persona()

    @property
    def is_configured(self) -> bool:
        return bool(self._base_url) and bool(self._api_key)

    def _load_persona(self) -> str:
        try:
            return self._persona_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            log.warning("Не удалось прочитать persona %s: %s", self._persona_path, exc)
            return "Ты — Мартин, голосовой компаньон."

    def _endpoint(self) -> str:
        """Единственное место сборки URL [У3]."""
        if not self._base_url:
            raise LlmError(STAGE_CONFIG, "llm_base_url пуст")
        return f"{self._base_url}/v1/chat/completions"

    def _system_prompt(self, language: str | None) -> str:
        prompt = self._persona
        if language:
            prompt += f"\n\nЯзык пользователя: {language}. {_LANG_RULE}"
        else:
            prompt += f"\n\n{_LANG_RULE}"
        return prompt

    def complete(self, user_text: str, language: str | None) -> ChatReply:
        if not self.is_configured:
            raise LlmError(STAGE_CONFIG, "LLM не настроен (base_url или API-ключ)")
        if not user_text or not user_text.strip():
            raise LlmError(STAGE_CONFIG, "пустой текст пользователя")
        url = self._endpoint()
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": self._system_prompt(language)},
                {"role": "user", "content": user_text},
            ],
            "temperature": 0.7,
            "max_tokens": 300,
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        started = time.monotonic()
        try:
            if self._transport_factory is not None:
                transport = self._transport_factory()
                response = transport.post(
                    url, headers=headers, json=payload, timeout=self._timeout_s
                )
            else:
                import httpx2

                with httpx2.Client(timeout=self._timeout_s) as client:
                    response = client.post(url, headers=headers, json=payload)
        except LlmError:
            raise
        except Exception as exc:
            # тело/заголовки не логируем: Authorization не должен попадать в лог
            log.error("Ошибка запроса LLM (%s): %s", STAGE_REQUEST, exc)
            raise LlmError(STAGE_REQUEST, f"запрос не удался: {exc}") from exc

        status = getattr(response, "status_code", None)
        if status != 200:
            body = ""
            try:
                body = str(response.text)[:200]
            except Exception:  # noqa: BLE001 — тело вторично
                body = ""
            log.error("LLM HTTP %s (%s): %s", status, STAGE_REQUEST, body)
            raise LlmError(STAGE_REQUEST, f"HTTP {status}: {body}")

        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except Exception as exc:
            log.error("Некорректный ответ LLM (%s): %s", STAGE_RESPONSE, exc)
            raise LlmError(STAGE_RESPONSE, f"некорректный формат ответа: {exc}") from exc
        if not isinstance(content, str) or not content.strip():
            raise LlmError(STAGE_RESPONSE, "пустой content в ответе")
        processing_s = time.monotonic() - started
        return ChatReply(text=content.strip(), model=self._model, processing_s=processing_s)
