"""Настройки приложения: значения по умолчанию и загрузка/сохранение config.json."""

from __future__ import annotations

import json
import logging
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


def config_path(base_dir: Path) -> Path:
    return base_dir / CONFIG_FILE_NAME


def load_config(path: Path) -> Config:
    """Читает config.json; при отсутствии или ошибке возвращает значения по умолчанию."""
    if not path.exists():
        log.info("Конфиг %s не найден, используются значения по умолчанию", path)
        return Config()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Не удалось прочитать %s (%s), используются значения по умолчанию", path, exc)
        return Config()
    if not isinstance(raw, dict):
        log.warning("Конфиг %s имеет неверный формат, используются значения по умолчанию", path)
        return Config()
    return _from_dict(raw)


def save_config(path: Path, cfg: Config) -> None:
    """Сохраняет конфиг в JSON."""
    path.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log.debug("Конфиг сохранён в %s", path)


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
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not 0.1 <= value <= 3600
        ):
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
    raise ValueError(name)
