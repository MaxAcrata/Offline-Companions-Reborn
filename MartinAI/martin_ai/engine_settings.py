"""Explicit model-engine choice; secrets live only in Windows Credential Manager."""

from __future__ import annotations

import ctypes
import re
from ctypes import wintypes

from .state_policy import HomeError, read_json
from .state_store import STATE_NAME, atomic_json

MODES = {
    "local": "Локальная модель",
    "openai": "OpenAI API (облако)",
    "magnitude": "Magnitude (локально)",
    "lora": "Qwen3.5-4B + Martin LoRA",
}
TARGET = "MartinAI/OpenAI/APIKey"


def path_for(project):
    return project / STATE_NAME / "engine-settings.json"


def defaults():
    return {
        "schema_version": 1,
        "mode": "local",
        "model": "gpt-4.1-mini",
        "cloud_consent": False,
    }


def validate(data):
    if (
        not isinstance(data, dict)
        or set(data) != set(defaults())
        or type(data["schema_version"]) is not int
        or data["schema_version"] != 1
        or not isinstance(data["mode"], str)
        or data["mode"] not in MODES
        or type(data["cloud_consent"]) is not bool
        or not isinstance(data["model"], str)
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}", data["model"]) is None
        or (data["mode"] == "openai" and not data["cloud_consent"])
    ):
        raise HomeError("invalid_engine_settings")
    return data


def load(project):
    path = path_for(project)
    return validate(read_json(path)) if path.exists() else defaults()


def save(project, data):
    validate(data)
    path = path_for(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, data)


def valid_key(key):
    return (
        isinstance(key, str)
        and re.fullmatch(r"sk-[A-Za-z0-9_-]{16,512}", key) is not None
    )


class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def vault():
    try:
        api = ctypes.WinDLL("Advapi32", use_last_error=True)
        api.CredReadW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.POINTER(Credential)),
        ]
        api.CredReadW.restype = wintypes.BOOL
        api.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        return api
    except (AttributeError, OSError):
        raise HomeError("credential_store_unavailable") from None


def get_key():
    api = vault()
    pointer = ctypes.POINTER(Credential)()
    if not api.CredReadW(TARGET, 1, 0, ctypes.byref(pointer)):
        if ctypes.get_last_error() == 1168:
            raise HomeError("openai_key_missing")
        raise HomeError("credential_store_unavailable")
    try:
        record = pointer.contents
        if not 1 <= record.CredentialBlobSize <= 1024:
            raise HomeError("openai_key_invalid")
        key = ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize).decode(
            "ascii"
        )
        if not valid_key(key):
            raise HomeError("openai_key_invalid")
        return key
    except UnicodeError:
        raise HomeError("openai_key_invalid") from None
    finally:
        api.CredFree(pointer)


def set_key(key):
    if not valid_key(key):
        raise HomeError("openai_key_invalid")
    api = vault()
    raw = key.encode("ascii")
    blob = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    record = Credential(
        Type=1,
        TargetName=TARGET,
        CredentialBlobSize=len(raw),
        CredentialBlob=blob,
        Persist=2,
        UserName="MartinAI",
    )
    try:
        if not api.CredWriteW(ctypes.byref(record), 0):
            raise HomeError("credential_store_unavailable")
    finally:
        ctypes.memset(blob, 0, len(raw))


ERRORS = {
    "openai_key_missing": "OpenAI: API-ключ не задан. Откройте настройку OpenAI.",
    "openai_key_invalid": "OpenAI: неверный формат API-ключа.",
    "credential_store_unavailable": "Хранилище учётных данных Windows недоступно.",
    "openai_auth_failed": "OpenAI: ключ отклонён (401). Проверьте ключ проекта.",
    "openai_access_denied": "OpenAI: доступ запрещён (403).",
    "openai_model_unavailable": (
        "OpenAI: модель недоступна (404). Проверьте ID и доступ проекта."
    ),
    "openai_rate_or_quota": (
        "OpenAI: лимит запросов или API-баланса (429). Автоповтора нет."
    ),
    "openai_network_error_no_retry": (
        "OpenAI: ошибка сети или тайм-аут. Автоповтора нет."
    ),
    "openai_payload_denied": "OpenAI: запрос отклонён локальной проверкой данных.",
    "openai_service_error": "OpenAI: ошибка сервиса. Автоповтора нет.",
    "openai_protocol_error": "OpenAI: некорректный ответ сервиса. Автоповтора нет.",
    "openai_invalid_reply": (
        "OpenAI: ответ пуст, обрезан или содержит недопустимые данные. Автоповтора нет."
    ),
    "invalid_engine_settings": "Неверные настройки движка; файл не сброшен.",
    "backend_asset_missing": "Файл локального движка или модели отсутствует.",
    "backend_port_in_use": "Порт локального движка уже занят.",
    "backend_start_failed": "Не удалось запустить движок. Проверьте файлы и права.",
    "magnitude_unavailable": (
        "Magnitude недоступен. Запустите службу Magnitude (magnitude serve) "
        "или Start-A14-Magnitude.bat и повторите."
    ),
    "magnitude_model_required": (
        "Magnitude: установите одну модель или укажите точный ID установленной "
        "модели в MARTIN_MAGNITUDE_MODEL."
    ),
    "lora_base_missing": (
        "Qwen3.5-4B + Martin LoRA: локальный каталог базовой модели не найден. "
        "Прежний движок сохранён; автозагрузки нет."
    ),
    "lora_base_incomplete": (
        "Qwen3.5-4B + Martin LoRA: в каталоге базы нет config.json или весов. "
        "Прежний движок сохранён."
    ),
    "lora_adapter_missing": (
        "Qwen3.5-4B + Martin LoRA: каталог PEFT-адаптера не найден. "
        "Прежний движок сохранён."
    ),
    "lora_adapter_incomplete": (
        "Qwen3.5-4B + Martin LoRA: у адаптера нет adapter_config.json или "
        "adapter_model.safetensors. База не подменяет адаптер; движок не изменён."
    ),
    "lora_adapter_config_invalid": (
        "Qwen3.5-4B + Martin LoRA: adapter_config.json не подтверждает PEFT LoRA 8/16 "
        "для causal-LM. Движок не изменён."
    ),
    "lora_adapter_base_mismatch": (
        "Qwen3.5-4B + Martin LoRA: адаптер обучен для другой базовой модели. "
        "Совместимость не подтверждена; движок не изменён."
    ),
    "lora_runtime_missing": (
        "Qwen3.5-4B + Martin LoRA: в окружении GUI нет torch/transformers/peft. "
        "Установка автоматически не выполняется; прежний движок сохранён."
    ),
    "lora_adapter_not_applied": (
        "Qwen3.5-4B + Martin LoRA: адаптер не подключился (нет LoRA-слоёв). "
        "Ответ базовой модели не считается работой LoRA."
    ),
    "lora_runtime_failed": (
        "Qwen3.5-4B + Martin LoRA: база или адаптер не загрузились. "
        "Автоповтора и облачной подмены нет."
    ),
    "lora_generation_empty": (
        "Qwen3.5-4B + Martin LoRA: модель вернула пустой ответ. Автоповтора нет."
    ),
    "lora_smoke_unexpected_reply": (
        "Qwen3.5-4B + Martin LoRA: проверочная генерация не вернула ожидаемый ответ."
    ),
    "lora_payload_denied": (
        "Qwen3.5-4B + Martin LoRA: локальный запрос отклонён проверкой данных."
    ),
    "lora_smoke_timeout": (
        "Qwen3.5-4B + Martin LoRA: проверочная генерация не уложилась во время. "
        "Дочерний процесс остановлен; прежний движок сохранён."
    ),
    "kto_pipeline_missing": (
        "KTO: пакет learning_kto06 не найден рядом с MartinAI. Обучение недоступно."
    ),
    "kto_dependency_missing": (
        "KTO: в окружении GUI нет зависимости Python (например PyYAML). "
        "Установка автоматически не выполняется."
    ),
    "kto_invalid_settings": (
        "KTO: файл настроек интерфейса повреждён; выбор не изменён."
    ),
    "kto_invalid_input": "KTO: проверьте поля оценки.",
    "kto_config_error": "KTO: конфигурация обучения отклонена.",
    "kto_storage_error": "KTO: база обучения недоступна.",
    "kto_cycle_error": "KTO: цикл не выполнен; подробности в окне KTO.",
    "kto_no_active_cycle": "KTO: нет активного цикла для отмены.",
    "kto_disabled_by_user": "KTO выключен переключателем: цикл не запускается.",
}


def public_error(code):
    return ERRORS.get(code, "Движок недоступен. Проверьте настройки; автоповтора нет.")
