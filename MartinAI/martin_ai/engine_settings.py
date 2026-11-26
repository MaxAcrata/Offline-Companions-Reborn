"""Explicit model-engine choice; secrets live only in Windows Credential Manager."""

from __future__ import annotations

import ctypes
import re
from ctypes import wintypes

from .chasm_memory_policy import HomeError, read_json
from .chasm_memory_store import atomic_json

MODES = {
    "local": "Локальная модель",
    "openai": "OpenAI API (облако)",
    "magnitude": "Magnitude (локально)",
}
TARGET = "MartinAI/OpenAI/APIKey"


def path_for(project):
    return project / ".chasm-memory-a7/engine-settings.json"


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
    path.parent.mkdir(exist_ok=True)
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
    "magnitude_unavailable": (
        "Magnitude недоступен. Запустите службу Magnitude (magnitude serve) "
        "или Start-A14-Magnitude.bat и повторите."
    ),
}


def public_error(code):
    return ERRORS.get(code, "Движок недоступен. Проверьте настройки; автоповтора нет.")
