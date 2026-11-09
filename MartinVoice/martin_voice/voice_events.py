"""Small local event protocol: diagnostics never contain credentials or response bodies."""

from __future__ import annotations

import json
import os
import sys
import threading
import time

PREFIX = "[VOICE] "
_lock = threading.Lock()


def emit(stage: str, utterance: str = "", **fields) -> None:
    event = {"v": 1, "stage": stage, "utterance": utterance, "at": time.monotonic(), **fields}
    line = json.dumps(event, ensure_ascii=False, allow_nan=False)
    for key in ("MARTINBRIDGE_TOKEN", "MARTIN_VOICE_API_KEY"):
        secret = os.environ.get(key)
        if secret:
            line = line.replace(secret, "[скрыто]")
    with _lock:
        sys.stdout.write(PREFIX + line + "\n")
        sys.stdout.flush()


def describe(event: dict) -> str:
    command = event.get("command", "")
    stage = event.get("stage")
    labels = {
        "recognized": "Распознано",
        "routed": "Команда определена",
        "target_confirmed": "Подтверждена цель Follow",
        "queued": "В очереди отправки",
        "sending": "Попытка отправки",
        "sent": "Отправлено",
        "accepted": "Принято Bridge",
        "mode_confirmed": "Подтверждён режим",
        "unverified": "Фактическое действие не проверено",
        "not_sent": "Не отправлено",
        "unknown": "Исход отправки неизвестен; автоматически не повторять",
        "observation_timeout": "Окно наблюдения истекло; это не доказывает невыполнение",
        "observation_error": "Нет подтверждения наблюдения; команда не повторяется",
        "stopped": "Наблюдение остановлено; отправленная команда не отменена",
    }
    label = labels.get(stage, str(stage))
    if stage == "recognized":
        return (
            f"{label} ({event.get('language', '?')}, STT {event.get('stt_ms', 0):.1f} мс): "
            f"{event.get('text', '')}"
        )
    if stage == "http":
        return f"HTTP {event.get('method')}: {event.get('elapsed_ms', 0):.1f} мс"
    if stage == "recorded":
        return f"WAV готов: завершение записи {event.get('finalize_ms', 0):.1f} мс"
    if stage == "unverified" and event.get("status") in {"refused", "aborted"}:
        outcome = (
            "Bridge отказал в действии"
            if event["status"] == "refused"
            else "Bridge прервал команду/наблюдение"
        )
        return (
            f"{outcome}: {command} · {event.get('reason', '')}. Фактическое действие не проверено."
        )
    if stage == "unverified" and event.get("reason") == "observation_window_expired":
        return (
            "Фактическое действие не проверено. Окно наблюдения истекло; "
            "это не доказывает невыполнение."
        )
    suffix = event.get("reason", "")
    return f"{label}: {command}" + (f" · {suffix}" if suffix else "")
