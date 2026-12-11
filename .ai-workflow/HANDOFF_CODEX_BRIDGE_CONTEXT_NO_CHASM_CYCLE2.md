# Исправления по аудиту MartinAI без Chasm

Ветка `mimo/martin-bridge-context-02`, HEAD `82bb6f71e43a406fe515ebfcdda5055d03d2bd4f`. Стадия `awaiting_review` перед вторым аудитом из трёх. Предыдущий отчёт — `REVIEW_CODEX_BRIDGE_CONTEXT_NO_CHASM_CYCLE1.md`. Коммиты, пуш и развёртывание не выполнялись.

## Ответы на замечания

1. Прямой OpenAI-движок защищает значение ключа из Windows Credential Manager и токен Bridge при проверке тела запроса и ответа. Тест использует синтетические значения и подменяет HTTPS. Отклонённый ответ до записи истории не доходит.
2. Ожидаемые ошибки запуска модели преобразуются в коды отказа. Недоступные файлы и занятый порт не лишают сессию фактических ответов. Событие ошибки движка не сбрасывает валидный снимок Bridge.
3. Предыдущий выбор сохраняется при переключении всех поддерживаемых движков. Смена подтверждается отдельным событием `engine_ready`. Обычное приглашение к вводу может появиться без модели. Отдельные ошибки диалога и Bridge сами по себе не запускают откат.
4. Фраза «сейчас я собираю древесину» требует подтверждения активным контроллером. Проверены три состояния контроллера и отдельный отказ для неподтверждённого завершения работы.
5. Шаблон LoRA отключает режим размышления. Smoke требует однословный ответ «готово» и проверяет факт подключения адаптера. В инструкции приведён запуск GUI с `.venv-lora`.
6. Скрипт Magnitude выбирает режим в GUI. Рантайм загружает список моделей и подставляет подтверждённый ID. Для нескольких установленных моделей доступен явный выбор через `MARTIN_MAGNITUDE_MODEL`. Клиент проверен HTTP-заглушкой. [Описание маршрутов Magnitude](https://github.com/magnitudedev/magnitude/issues/190)
7. Отрицательные проверки чисел здоровья теперь применяются к тексту ответа без отметки времени.

Сквозной запуск на временной копии обнаружил чтение примеров Persona из каталога `chasm`. Прямой диалог теперь читает папку `persona`. Манифесты совместимости и голосовых ресурсов скопированы в `combat-compat.json` и `MartinAI/voice-assets-lock.json`. Старые файлы оставлены в архиве. Существующий голосовой рантайм и три голосовых ресурса соответствуют хешам в новых файлах.

## Проверки

- Полный прогон из `MartinAI` с временным состоянием и локальными соединениями, `python -B -m pytest -q -p no:cacheprovider` — 2432 теста прошли, код 0.
- `python -B -m ruff check --no-cache martin_ai martin_live tests`, `python -B -m ruff format --check --no-cache martin_ai martin_live tests` и `python -B -m bandit -r martin_ai -q` вернули 0.
- `python -B -m martin_ai.lora_engine --smoke` в `.venv-lora` с офлайн-переменными вернул 0, `reply_chars=6`, `lora_modules=104`, `rank=8`, `alpha=16`, `device=cpu`.
- В реальном окне Tk на временной копии без папки `chasm` после `backend_asset_missing` и `backend_port_in_use` получен ответ «Здоровье 41 из 100» через тестовый Bridge. В обоих случаях дочерний процесс завершился после закрытия панели.
- В том же окне с реальным адаптером на вопрос «Мартин, ты готов к разговору?» получен ответ «Готов. Говори — я слушаю, а не хихикаю.». Источник — модель, генерация заняла 33,3 секунды на CPU. Дочерний процесс завершился после закрытия окна.
- Magnitude проверен на loopback HTTP с реальными GET `/inference/v1/models` и POST `/inference/v1/chat/completions`. На этой машине `magnitude serve --help` сообщает, что движок не установлен. Проверка с настоящим процессом Magnitude и его моделью остаётся открытой.
- Реальный Valheim и воспроизведение звука в этом прогоне не использовались.

## Контрольная сумма рабочей копии

`BRIDGE_CONTEXT_NO_CHASM_CYCLE2_MANIFEST.json` содержит HEAD, SHA-256 исходных байтов 115 рабочих файлов и общий SHA-256 `cf7114f76b7eceb8440319280e41a6d5ef258ddae7f7df3e8f705531e953320e`. Включены 40 изменённых отслеживаемых файлов и 75 новых файлов, в том числе весь набор исходников LoRA, KTO и новые манифесты. Сгенерированные результаты, окружения, пользовательские данные и сами отчёты находятся за рамками этой выборки.

Для воспроизведения запусти из корня проекта в Python 3.12.

```python
import hashlib
import json
import subprocess
from pathlib import Path

path = Path(".ai-workflow/BRIDGE_CONTEXT_NO_CHASM_CYCLE2_MANIFEST.json")
manifest = json.loads(path.read_text(encoding="utf-8"))
payload = {
    "head": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    "files": {
        name: hashlib.sha256(Path(name).read_bytes()).hexdigest()
        for name in manifest["files"]
    },
}
canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
assert hashlib.sha256(canonical.encode("ascii")).hexdigest() == manifest["sha256"]
print(manifest["sha256"])
```
