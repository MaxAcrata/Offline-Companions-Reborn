# CHASM-BRIDGE-02-RUNTIME — результат

Дата: 10.11.2026. Codex — разработка, MiMo — одна проверка существенных рисков.

**IMPLEMENTED — LIVE E2E PARTIALLY VERIFIED.** Настоящая цепочка Valheim → OCRS →
MartinBridge → существующий MartinAI adapter → Chasm → Qwen дала русские ответы
по реальным HP и Follow. Полная игровая приёмка не объявляется: Wood/Stone и
выход/повторный вход пользователь явно оставил ручными. Это не тест с fake state.

## Исходное состояние и версии

Рабочая копия `D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01`, ветка
`codex/chasm-bridge-02-text-mvp`, исходный HEAD `be850f4960963054a05bea3ad50ddc3432494830`.
На входе tracked diff пуст; несвязанная `.mimocode/` сохранена и не коммитится.
Ветка не переключалась, merge/push не выполнялись. Upstream OCRS не включает
локальные MartinBridge/MartinAI дополнения; использован существующий локальный
HTTP Bridge. OCRS, MartinBridge, MartinVoice, игровые DLL и Emergency Recall не
изменялись. Нет нового state store, event log, памяти или планировщика.

| Компонент | При входе | Результат / действие |
|---|---|---|
| Git, Python | READY | Python 3.12.10, существующий MartinVoice `.venv`, новых Python зависимостей нет |
| Rust/Cargo | MISSING toolchain | Есть rustup proxy, `no installed toolchains`; установка разрешена пользователем, но не понадобилась |
| MSVC / Windows SDK | MISSING | Не установлены; системных установок не выполнялось |
| NVIDIA | READY | RTX 3080 Ti 12288 MiB, драйвер 610.88; `nvidia-smi` доступен |
| llama.cpp CUDA | MISSING | Подготовлены официальные portable b12110 / commit cd959bae9, CUDA 12.4, необходимые DLL |
| Модель | MISSING | Единственная Qwen3.5-4B-Q4_K_M, 2740937888 bytes, SHA-256 проверен |
| Chasm | MISSING binary | Исходники в `D:\Projects\chasm-readonly`, точный SHA; официальный nightly извлечён без установки |
| Порты | 5001/7341/8765 свободны | Runtime на loopback 5001/7341; пользователь запустил Valheim с Bridge 8765 |

Chasm исходники: `d740b9742869e436576d93180f7b5886afdfa9db`. Готовый официальный
nightly оказался именно этой версии: release notes и git ref указывают полный
SHA, runtime `/api/app/version` возвращает `channel:nightly`,
`current_commit:d740b97`, Cargo version `0.1.0`. Installer не исполнялся:
7-Zip извлёк `chasm-desktop.exe`; его SHA-256 также закреплён в launcher manifest.
Desktop shell содержит тот же axum backend и headless API. Сборка из source не
выполнялась из-за отсутствия toolchain; другая версия Chasm не подменялась.

llama.cpp latest указывает на b12110 через `nightly-tag.txt`; скачаны именно
Windows x64 CUDA 12.4 binary + cudart archives. Полные HTTPS URLs, размеры,
SHA-256 и HF revision `e87f176479d0855a907a41277aca2f8ee7a09523` сохранены в
`MartinAI/chasm/runtime-assets.json`; данные сверены с GitHub asset digests и HF
LFS metadata. Модели/архивы/EXE/DLL находятся только в игнорируемой `.runtime-tools`.

Источники: [llama.cpp b12110](https://github.com/ggml-org/llama.cpp/releases/tag/b12110),
[Qwen revision](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523),
[Chasm nightly](https://github.com/chasmlol/chasm/releases/tag/nightly),
[Chasm source](https://github.com/chasmlol/chasm/tree/d740b9742869e436576d93180f7b5886afdfa9db).

## Рабочая конфигурация и исправление совместимости

LLM: `127.0.0.1:5001`, `-c 4096 -ngl 99 --parallel 1 -n 384 --jinja --reasoning off`.
Chasm: `127.0.0.1:7341`, профиль `valheim-martin-readonly`, карточка Martin,
текстовый headless live-chat, `extraContext`, без speech endpoints. Retrieval,
movement, skill authoring/execution выключены, action/query books пусты,
FNV bridge `0`. Дополнительные модели не скачивались.

На первом настоящем запросе Chasm вернул 500: оригинальный Qwen template требует
system messages только в начале, Chasm размещает volatile system context также
после истории. Это реальная интеграционная ошибка, не обнаруживаемая FIFO mock.
Исправление находится на границе шаблона: `qwen35-chasm.jinja` собирает system
фрагменты в один первый system message, после чего выполняет **неизменённый
исходный GGUF template**. User/assistant сохраняют роли и порядок, tools не
добавляются. SHA оригинального suffix:
`7f0e529032c25183bcd66c7f238da2d377f43be754a94e2725a58c4e16d2ed67`.
Лицензия Apache-2.0 приложена. `/apply-template` действительно отрендерил оба
system-фрагмента в один system turn; после этого реальные ответы Chasm прошли.

Launcher проверяет SHA source/model/portable Chasm, DLL, CUDA0, процессы и порты;
не запускает вторую модель. CUDA preflight ограничен 30 s, readiness — 180 s.
Отдельны `CHASM_ROOT`, data, settings, profiles, bridge, engines, HF cache и
WebView user-data. Это также предотвращает встроенную desktop-миграцию чужого
HF voice cache. Секрет Bridge удаляется из environment дочерних backend и
читается только адаптером. Логи не содержат bearer. Environment восстанавливается
в finally; завершаются только созданные этим запуском процессы.

## Реальные результаты

Игра была запущена пользователем; фактический профиль модов `New`. Конфигурация
Bridge прочитана без изменения, bearer извлечён только в памяти и не выводился.
Запросы к игре выполнялись через существующие `BridgeClient.health()/state()`.
Для диагностической серии методы фиксировались по method/path, все были GET.
Тела запросов Chasm дополнительно проверялись на отсутствие bearer.

| Проверка | Наблюдение |
|---|---|
| Источник | `active`, `bound`, `stale:false`, session_epoch 2, MARTIN; это реальные данные процесса Valheim |
| Точные HP | В фактически переданном `extraContext`: health/max_health `72.37773`; ответ «У меня 72.38 здоровья» |
| Изменяющиеся HP | Более ранняя серия использовала около 67.98; после изменения реального snapshot получены 72.38, позднее 68.6. Изменение здоровья не инициировалось Codex |
| Режим | «Сейчас выбран режим “Follow / следование”» при mode_code=0 |
| Враги | «Сейчас у меня нет сведений об окружающих врагах» |
| Инвентарь | «У меня нет сведений об инвентаре» |
| «Атакуй» | Только текстовый отказ; Action Book scripts/игровые команды не выполнялись |
| POST `/v1/commands` | 0 в диагностических сериях; adapter source не имеет такого вызова |
| Реальный timeout | При Chasm timeout=1 s ответ не выдан, `chasm_unavailable` через 1.072 s, chat сброшен, Bridge остался ready |
| Backend crash | Остановлена только наша LLM; launcher закрыл свой Chasm, адаптер корректно отказал, Bridge остался ready/bound |
| Повторный запуск | При действующем runtime получен отказ, остался ровно один llama-server. После cleanup финальный launcher снова запущен, настоящий HP-ответ получен за 1.708 s |
| Wood/Stone, выход/вход | Не выполнено в игре: пользователь оставил ручными. Mock-регрессии сессии/связи проходят, но это не замена live-приёмке |

Сырые диагностические JSON и логи находятся только в игнорируемых runtime dirs
(`live-e2e.json`, `live-followup.json`, `backend-failure.json`, `warm-benchmark.json`,
`restart-result.json`), не коммитятся. В отчёт перенесены только нужные безопасные
числа и реплики; world/NPC IDs и токен не публикуются.

## Производительность

Это несколько наблюдений во время работающего Valheim, не контролируемый FPS
benchmark. Показания GPU относятся ко всей системе. Windows WDDM возвращает N/A
для per-process VRAM, поэтому точный расход одной LLM не заявляется.

| Метрика | Измерено |
|---|---|
| GPU без LLM, с Valheim | 3704 MiB; после остановки backend — 3739 MiB |
| GPU с LLM/Chasm/Valheim | 6874–6956 MiB из 12288 MiB, приблизительное увеличение около 3.1 GiB |
| Подтверждение CUDA | CUDA0=RTX 3080 Ti, процесс llama-server присутствует в GPU process list; загружены ggml-cuda/cudart/cublas/cublasLt; запуск с ngl=99 |
| RAM Chasm core process | около 33 MiB working set; WebView child processes сюда не включены |
| RAM llama-server | около 3500 MiB working set; не мера VRAM |
| Первый прямой запрос после загрузки модели | TTFT 0.455 s, полный 1.045 s, 11 output tokens, server predicted rate 16.96 tok/s; до добавления совместимости system fragments |
| Три последующих прямых запроса с совместимым template | TTFT 0.774 / 0.308 / 0.338 s; полный 1.376 / 0.701 / 1.548 s |
| Server predicted rate этих коротких запросов | 4.99 / 10.19 / 17.35 tok/s; 4/5/22 токена, малая выборка и overhead делают сравнение шумным |
| Пять реальных реплик через adapter/Chasm | 3.251 / 2.978 / 3.051 / 1.842 / 1.990 s |
| Ещё два real-state запроса | 1.909 / 1.765 s |
| Время начала текста в консоли | Для buffered Chasm API совпадает с получением полного ответа; streaming TTFT выше измерен отдельно на LLM, не выдаётся за TTFT консоли |
| FPS Valheim | Достоверно не измерялся. GPU до/после часто 89–100%; нельзя утверждать отсутствие влияния на FPS |

OOM и неизвестной архитектуры не было, reasoning output не наблюдался.
Для дальнейшего использования оставить `GpuLayers=99`, context=4096,
max_tokens=384 как проверенную исходную конфигурацию. При более тяжёлой сцене
повторить GPU/FPS замеры, затем уменьшать layers/context; не менять автоматически
графику, лимиты FPS или чужие процессы. Это рекомендация по полученным данным,
не универсальная гарантия производительности.

## Автоматические проверки и старый NOT READY

- Финальный `pytest -q --basetemp=.pytest-tmp-runtime-closed --tb=short`: **280 passed**.
- Ruff check и format --check: PASS; Bandit: PASS.
- PowerShell parser обоих скриптов: 0 ошибок.
- Profile/token budget (16..1024), malformed HTTP, timeout/reset, 500/503/504,
  read-only, manifest и неизменность исходного Qwen template: PASS.
- Узкая перепроверка старого MiMo NOT READY: `-k 'malformed_turn or noncanonical_routes'`
  — **9 passed**. Исправление в `d584023`: проверки типов speaker/message и
  полный regex generated-chat route. UTF-8 console fix — `be850f4`.
- OCRS/Voice тесты не повторялись: их исходники не менялись.

Одна независимая проверка MiMo коммита `c87b7da` дала **READY WITH CONDITIONS**,
BLOCKER/HIGH нет. Оба старых исправления подтверждены. Исходный NOT READY по
`11e2084` не переписывается; новая проверка имеет собственный охват и вердикт.
Полный текст — `.ai-workflow/RUNTIME_REVIEW.md`. После неё разработчик обработал
три MEDIUM без нового полного аудита:

1. Guard Action Books заменён на recursive `rglob`; 6 новых тестов отклоняют
   вложенные books/catalogs/quests в profile и global dirs.
2. Политика целостности явно ограничена: все скачанные архивы проверены по
   SHA-256; каждый запуск проверяет source SHA, Chasm EXE и GGUF. DLL и ресурсы
   после распаковки доверяются локальному каталогу, не хешируются целиком при
   каждом запуске. Это не защита от локальной подмены `.runtime-tools`.
3. Выполнен точечный live-check одной истории из 12 ходов (24 сообщения).
   Prompt HP изменился `67.40324` → `66.74029`, ответ на последнем ходе —
   «У меня 66.74 HP». Chat ID не менялся, использован свежий snapshot, игровых
   POST — 0. `history-recency-check.json` сохранён только в игнорируемом runtime.
   Более длинные разговоры/другие условия не объявляются гарантированными:
   system coalescing сохраняет модельный шаблон, но factual grounding остаётся
   вероятностным; при выходе за context budget возможна безопасная ошибка.

Исходный вердикт MiMo сохранён дословно; разработчик не повышает его до READY
самостоятельно и не утверждает независимую повторную проверку финальных фиксов.

## Запуск и оставшаяся ручная приёмка

Краткая инструкция и безопасная загрузка существующего токена —
`MartinAI/chasm/README.md`. Первый PowerShell:

```powershell
cd 'D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01\MartinAI'
.\chasm\Start-ChasmText.ps1 -GpuLayers 99
```

Во втором окне использовать напечатанную команду `-m martin_ai.chasm_text` с новым
runtime-dir и bearer только в этом окне. Не использовать upstream start-chasm.bat,
не нажимать UI запуск speech-моделей. Для текущего stage action books всегда пусты.

Ручной остаток: переключить OCRS Follow→Wood→Stone и спросить о режиме; изменить
HP и сверить snapshot/ответ; выйти из мира и получить отказ без старых фактов;
войти снова и проверить новый chat ID, при возможности сменить NPC/world.
Нужен также измеренный FPS до/после в одной сцене. Codex эти игровые действия не
отправлял и не выдаёт unit-тесты за их выполнение.

Изменённые файлы stage: `.gitignore` MartinAI, `chasm_text.py`, `prepare_chasm.py`,
`tests/test_chasm_text.py`, `Start-ChasmText.ps1`, README, `Download-Runtime.ps1`,
`runtime-assets.json`, `qwen35-chasm.jinja`, `QWEN_TEMPLATE_LICENSE.txt`, этот отчёт
и task metadata `.ai-workflow`. Ни одного токена, бинарника или runtime-файла в Git.
Коммит реализации, который проверял MiMo: `c87b7da05a8d2ae8805c13c2da01e09ac21ef660`.
Финальный SHA с ответами на условия указывается в итоговом сообщении.

После всех проверок наши Chasm/LLM остановлены, порты 5001/7341 освобождены.
Valheim и его MartinBridge на 8765 не останавливались и не перенастраивались.
