# Martin / Chasm — локальный текстовый runtime

Рабочая копия: `D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01`.
Результаты живой проверки: `docs/CHASM_BRIDGE_02_RUNTIME_RESULT.md` в этой копии.

## Подготовка Windows

Уже проверены RTX 3080 Ti / драйвер 610.88, llama.cpp b12110 CUDA 12.4,
единственная `Qwen3.5-4B-Q4_K_M.gguf` и официальный portable Chasm d740b974.
Модели, EXE/DLL и runtime игнорируются Git. Никаких STT/TTS/music моделей.

```powershell
cd 'D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01\MartinAI'
.\chasm\Download-Runtime.ps1
```

Команда нужна только при отсутствии portable-файлов. Она скачивает одну модель
(2.74 GB), два официальных CUDA-архива и installer Chasm (только извлекает через
имеющийся 7-Zip, **не запускает installer**). Все размеры/SHA-256 заданы в
`runtime-assets.json`. Если rolling nightly изменится, проверка хеша откажет;
произвольная новая сборка не подставляется. На этой машине файлы уже подготовлены.

Политика целостности: при скачивании проверяются все архивы и модель; при каждом
запуске — source SHA, EXE Chasm и GGUF. Распакованные DLL и static/UI ресурсы
доверяются локальному каталогу после проверенной распаковки и повторно целиком не
хешируются; это не защита от локальной подмены файлов. При изменении/сомнении в
содержимом выполните Download-Runtime.ps1 при остановленном runtime: он проверит
архивы и восстановит поставляемые файлы. Не используйте `.runtime-tools` как общий
каталог для произвольных DLL или ресурсов.

Исходники Chasm находятся в `D:\Projects\chasm-readonly`, HEAD должен быть
`d740b9742869e436576d93180f7b5886afdfa9db`. Чистота checkout проверяется запуском.
Официальный извлечённый EXE также проверяется по SHA-256; `/api/app/version`
подтвердил `channel=nightly`, `current_commit=d740b97`. Rust/MSVC/SDK для этого
portable-варианта не требуются. Системные программы/драйверы не устанавливались.

## Запуск

В первом PowerShell (рекомендуется уже имеющийся PowerShell 7):

```powershell
cd 'D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01\MartinAI'
.\chasm\Start-ChasmText.ps1 -GpuLayers 99
```

По умолчанию: `127.0.0.1:5001` LLM, `127.0.0.1:7341` Chasm, контекст 4096,
один слот, максимум 384 выходных токена, `--reasoning off`. При нехватке VRAM
явно уменьшайте `-GpuLayers`, затем при необходимости `-ContextSize 2048`.
Valheim/другие процессы для освобождения VRAM скрипт не изменяет.

Скрипт печатает путь нового `.chasm-runs/<uuid>` и команду адаптера. Desktop
оболочка Chasm может показать своё окно; backend работает внутри неё. Не менять
настройки через UI и не нажимать запуск/установку моделей — нужная LLM уже поднята.
Скрипт не включает FNV, действия, голос, расписания, навыки или retrieval.
Используются изолированные ресурсы, HF-cache и WebView user-data. Bearer удаляется
из окружения дочерних backend-процессов. Повторный запуск при занятых портах или
существующем Chasm отклоняется. Ctrl+C останавливает только дочерние процессы.

Во втором PowerShell, **только для адаптера**, загрузите существующий секрет из
действующего профиля (наблюдавшийся профиль — `New`; заменить при другом профиле):

```powershell
cd 'D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01\MartinAI'
$cfg = Join-Path $env:APPDATA 'r2modmanPlus-local\Valheim\profiles\New\BepInEx\config\Martin.Bridge.cfg'
$tokenMatch = [regex]::Match([IO.File]::ReadAllText($cfg), '(?m)^HttpToken\s*=\s*([0-9a-fA-F]{64})\s*$')
if (!$tokenMatch.Success) { throw 'HttpToken не найден; конфигурация не изменена.' }
$env:MARTINBRIDGE_TOKEN = $tokenMatch.Groups[1].Value
& 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe' `
  -m martin_ai.chasm_text --runtime-dir '<путь, напечатанный первым окном>'
```

Не печатайте секрет, не пересылайте его в чат. `/quit` завершает клиент.
`--once 'Мартин, сколько у тебя здоровья?'` задаёт один вопрос и возвращает 0/1.
Для диагностического таймаута есть `--chasm-timeout 1` (обычно оставить 120).
Valheim должен использовать уже установленную HTTP-сборку Bridge с привязанным
Мартином. DLL/конфигурация игры этими скриптами не устанавливаются и не меняются.

## Совместимость Qwen и Chasm

Оригинальный GGUF-шаблон Qwen отклоняет system messages после истории.
Chasm использует такие фрагменты для динамического контекста. Файл
`qwen35-chasm.jinja` объединяет **только system-фрагменты** в первый system turn,
затем исполняет исходный шаблон модели без изменения его содержимого.
User/assistant не повышаются до system. Разметка и chat tokens Qwen сохранены;
это не замена модели/движка/адаптера. Происхождение и SHA оригинала записаны в
шаблоне; Apache-2.0 приложена в `QWEN_TEMPLATE_LICENSE.txt`. Проверено реальным
`/apply-template` и настоящими ответами через Chasm.

## Границы и проверки

Существующий `chasm_text.py` использует только `BridgeClient.health()/state()`,
allowlist фактов в `extraContext`, актуальную identity и новый chat/group ID по
миру/сессии/запуску. Враги, оружие, инвентарь UNKNOWN. Выбранный mode не является
результатом работы. Вызовов `/v1/commands` и интерпретатора actions/scripts нет.
История остаётся историей Chasm, save-sync не подключён. При ошибке/смене сессии
ответ отбрасывается, чат сбрасывается; generation автоматически не повторяется.

280 тестов MartinAI, Ruff check/format, Bandit и оба PowerShell parser проходят.
Настоящая цепочка Valheim → Bridge → адаптер → Chasm → Qwen проверена для HP,
Follow, неизвестных фактов и запроса атаки. Таймаут, падение backend и отказ
двойного запуска также проверены. Wood/Stone и выход/повторный вход пользователь
оставил ручными; их нельзя считать завершённой игровой приёмкой. Подробные
замеры и оставшийся чек-лист — в runtime-отчёте. Одна проверка MiMo дала
READY WITH CONDITIONS; ответы на три условия записаны в отчёте. Рекурсивный guard
исправлен, проверка свежести после 12 ходов одной истории прошла. Это не гарантия
корректности модели при любой длине разговора; контекст по-прежнему 4096 токенов.
