"""Настройки приложения: значения по умолчанию и загрузка/сохранение config.json."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path

log = logging.getLogger(__name__)

CONFIG_FILE_NAME = "config.json"

_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


@dataclass
class Config:
    """Параметры MartinVoice. device=None — выбрать микрофон при первом запуске."""

    device: int | None = None
    sample_rate: int = 16000
    channels: int = 1
    max_duration_s: float = 60.0
    ptt_key: str = "ctrl_l"
    output_dir: str = "recordings"
    log_level: str = "INFO"
    tail_ms: int = 120
    # Stage 3: голосовой ответ (STT → LLM → TTS)
    reply_enabled: bool = True
    llm_base_url: str = ""  # только корень сервера; "" = LLM выключен
    llm_model: str = "mimo-v2-flash"
    llm_api_key_env: str = "MARTIN_VOICE_API_KEY"  # ИМЯ env-переменной, не значение
    llm_timeout_s: float = 15.0
    tts_enabled: bool = True
    tts_backend: str = "piper"  # "piper" (локально) | "mimo" (облако, тест)
    tts_voice: str = "ru_RU-irina-medium"
    tts_voice_en: str = "en_US-lessac-medium"
    mimo_tts_voice: str = "mimo_default"  # голос MiMo-V2.5-TTS
    tts_base_url: str = ""  # "" = брать llm_base_url; только корень, без /v1/
    tts_speed: float = 1.0
    output_device: int | None = None  # None = системный дефолт
    # Martin Voice Commands V1: голосовые команды → MartinAI → MartinBridge
    command_enabled: bool = False
    command_bridge_port: int = 8765
    command_bridge_token_env: str = "MARTINBRIDGE_TOKEN"  # ИМЯ env-переменной, не значение


def config_path(base_dir: Path) -> Path:
    return base_dir / CONFIG_FILE_NAME


def load_config(path: Path) -> Config:
    """Читает config.json; при отсутствии или ошибке возвращает значения по умолчанию."""
    if not path.exists():
        log.info("Конфиг %s не найден, используются значения по умолчанию", path)
        return Config()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        log.warning("Не удалось прочитать %s (%s), используются значения по умолчанию", path, exc)
        return Config()
    if not isinstance(raw, dict):
        log.warning("Конфиг %s имеет неверный формат, используются значения по умолчанию", path)
        return Config()
    return _from_dict(raw)


def save_config(path: Path, cfg: Config) -> bool:
    """Сохраняет конфиг в JSON атомарно через уникальный временный файл.

    При ошибке исходный файл не изменяется. Временный файл создаётся
    с уникальным именем в том же каталоге. Дескриптор mkstemp() гарантированно
    закрывается, а собственный временный файл удаляется при любом исключении,
    включая KeyboardInterrupt. Ошибка очистки не подменяет исходную ошибку.

    Returns True при успехе, False при ошибке.
    """
    tmp_path: Path | None = None
    fd = -1
    fd_open = False
    success = False
    try:
        content = json.dumps(asdict(cfg), indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
        tmp_path = Path(tmp_name)
        fd_open = True
        f = open(fd, "w", encoding="utf-8")  # noqa: SIM115
        fd_open = False  # f теперь владеет fd
        with f:
            f.write(content)
        tmp_path.replace(path)  # атомарно на Windows (MoveFileEx)
        success = True
    except (OSError, UnicodeEncodeError) as exc:
        log.warning("Не удалось сохранить конфиг %s: %s", path, exc)
    finally:
        if fd_open and fd >= 0:
            with contextlib.suppress(OSError):
                os.close(fd)  # закрыть fd если open() не взял владение
        if not success and tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)  # удаляем только свой файл
    if success:
        log.debug("Конфиг сохранён в %s", path)
    return success


def _from_dict(raw: dict) -> Config:
    cfg = Config()
    for field in fields(Config):
        if field.name not in raw:
            continue
        try:
            setattr(cfg, field.name, _validated(field.name, raw[field.name]))
        except (TypeError, ValueError):
            log.warning(
                "Некорректное значение %s=%r в конфиге, оставлено по умолчанию",
                field.name,
                raw[field.name],
            )
    return cfg


def _validated(name: str, value: object) -> object:
    if name == "device":
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(value)
        return value
    if name == "sample_rate":
        if isinstance(value, bool) or not isinstance(value, int) or not 8000 <= value <= 192000:
            raise ValueError(value)
        return value
    if name == "channels":
        if isinstance(value, bool) or not isinstance(value, int) or value not in (1, 2):
            raise ValueError(value)
        return value
    if name == "max_duration_s":
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0.1 <= value <= 60:
            raise ValueError(value)
        return float(value)
    if name == "tail_ms":
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 2000:
            raise ValueError(value)
        return value
    if name in ("ptt_key", "output_dir"):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(value)
        return value
    if name == "log_level":
        if not isinstance(value, str) or value.upper() not in _LOG_LEVELS:
            raise ValueError(value)
        return value.upper()
    if name in ("reply_enabled", "tts_enabled", "command_enabled"):
        if not isinstance(value, bool):
            raise ValueError(value)
        return value
    if name in ("llm_base_url", "tts_base_url"):
        # У3: только корень сервера (http/https), без /v1/ и путей API
        if not isinstance(value, str):
            raise ValueError(value)
        url = value.strip()
        if url == "":
            return ""
        if not (url.startswith("http://") or url.startswith("https://")):
            raise ValueError(value)
        if "/v1/" in url or url.rstrip("/").endswith("/v1"):
            raise ValueError("укажите корень сервера без /v1/ и путей API")
        return url.rstrip("/")
    if name == "tts_backend":
        if not isinstance(value, str) or value not in ("piper", "mimo"):
            raise ValueError(value)
        return value
    if name == "mimo_tts_voice":
        if not isinstance(value, str) or not value.strip():
            raise ValueError(value)
        return value.strip()
    if name == "llm_model":
        if not isinstance(value, str) or not value.strip():
            raise ValueError(value)
        return value.strip()
    if name == "llm_api_key_env":
        if not isinstance(value, str) or not value.strip():
            raise ValueError(value)
        return value.strip()
    if name == "llm_timeout_s":
        bad = isinstance(value, bool) or not isinstance(value, int | float)
        if bad or not 1.0 <= value <= 120.0:
            raise ValueError(value)
        return float(value)
    if name == "command_bridge_port":
        if isinstance(value, bool) or not isinstance(value, int) or not 1024 <= value <= 65535:
            raise ValueError(value)
        return value
    if name == "command_bridge_token_env":
        if not isinstance(value, str) or not value.strip():
            raise ValueError(value)
        return value.strip()
    if name in ("tts_voice", "tts_voice_en"):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(value)
        return value.strip()
    if name == "tts_speed":
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0.5 <= value <= 2.0:
            raise ValueError(value)
        return float(value)
    if name == "output_device":
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(value)
        return value
    raise ValueError(name)
