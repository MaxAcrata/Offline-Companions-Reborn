# Уточнения пользователя к MARTIN-KTO-06

Рабочая копия и единственная область записи — D:\Projects\MARTIN-BRIDGE-CONTEXT-02 на ветке mimo/martin-bridge-context-02. Это уточнение заменяет рабочий каталог раздела 1, но сохраняет остальные требования ТЗ. Старый проект D:\Projects\Martin-Model-Training — только источник сведений при наличии безопасного доступа. При отказе внешнего чтения зафиксируй ограничение и продолжай на синтетических примерах. Не работай с реальными весами, настройками доступа, датасетами и адаптерами.

В этой рабочей копии создай отдельный каталог learning_kto06 с самостоятельным пакетом martin_learning, тестами, конфигом, примерами и документацией. Игровые компоненты, прежний аудит и другие задачи не изменяй. Сохрани текущий коммит как baseline, не коммить, не пушь и не добавляй фоновых служб. Реализация строго mock/dry-run по ТЗ. В начале создай learning_kto06/docs/MARTIN-KTO-06_REPORT.md и обновляй его по ходу работы. Отметь предварительный аудит, фактические тесты T01–T20, изменённые пути и ограничения. Отчёт и работа передаются Codex на независимую проверку. Предел независимых аудитов — три. Прежняя задача MartinBridge остаётся отдельной.

## Полное исходное ТЗ

Baseline Git: 82bb6f71e43a406fe515ebfcdda5055d03d2bd4f

# MARTIN-KTO-06 — Periodic Self-Learning Pipeline

**Рекомендуемая модель:** GPT-6.2  
**Уровень рассуждений:** High  
**Обоснование:** многокомпонентная задача, предусматривающая управление состояниями, автоматизацию обучения, предотвращение деградации модели и последующую интеграцию с игровым компаньоном.

## 1. Project Information

**Рабочий каталог:** `D:\Projects\Martin-Model-Training`

**Целевая модель:** Qwen3.5-4B.

**Метод будущего обучения:** KTO (Kahneman-Tversky Optimization).

**Технологии будущей интеграции:**

- Hugging Face TRL.
- KTOTrainer.
- PEFT.
- QLoRA.
- Существующий Martin LoRA Adapter.

## 2. Objective

Разработать автономную инфраструктуру периодического самообучения LLM на основании пользовательской обратной связи, получаемой в процессе эксплуатации игрового компаньона Martin.

Система должна быть подготовлена к последующему подключению реальной LLM, голосового интерфейса и игрового контекста.

На текущем этапе все операции, требующие LLM или GPU, должны выполняться через Mock Backend.

## 3. Restrictions

Строго запрещено:

- Подключать реальную LLM.
- Запускать фактическое обучение.
- Загружать веса Qwen3.5-4B.
- Изменять существующие LoRA-адаптеры.
- Модифицировать основной обучающий датасет.
- Изменять Offline Companions Reborn.
- Изменять MartinAI, MartinBridge или MartinVoice.
- Подключать Ollama или внешние LLM API.
- Автоматически активировать новые модели.
- Автоматически создавать Git-коммиты.
- Регистрировать активные фоновые задачи или системные службы.

Функционал должен быть отключён по умолчанию.

## 4. Preliminary Audit

Перед реализацией изучить существующий проект:

- Структуру обучающего pipeline.
- Форматы датасетов.
- Конфигурации QLoRA.
- Управление версиями адаптеров.
- Существующие Evaluation Scripts.
- EVAL_PROTOCOL и контрольные наборы.
- Наличие реализации KTO.
- Существующие механизмы логирования.

Максимально использовать существующие компоненты.

Не дублировать функционал.

Если предыдущие этапы MARTIN-KTO-01–05 не реализованы, определить необходимые интерфейсы и использовать заглушки. Не расширять текущую задачу до реализации всех предыдущих этапов.

## 5. Target Architecture

Создать следующие логические компоненты:

| Component | Responsibility |
|---|---|
| Feedback Collector | Приём пользовательских оценок |
| Feedback Storage | Хранение игрового опыта |
| Dataset Validator | Проверка обучающих примеров |
| Dataset Builder | Формирование KTO Dataset |
| Training Scheduler | Определение необходимости обучения |
| Training Backend | Интерфейс запуска обучения |
| Mock Training Backend | Имитация обучения |
| Evaluation Backend | Интерфейс проверки качества |
| Mock Evaluation Backend | Имитация Evaluation |
| Model Registry | Управление версиями адаптеров |
| Learning Orchestrator | Управление полным циклом |
| Learning Reports | Формирование отчётов |

## 6. Feedback Collection

Подготовить универсальный интерфейс приёма обратной связи.

Будущие источники:

- MartinAI.
- MartinVoice.
- Игровая телеметрия MartinBridge.
- Ручная оценка пользователя.

Поддерживаемые команды:

| Feedback | Action |
|---|---|
| Хороший пример | POSITIVE |
| Плохой пример | NEGATIVE |
| Плохой пример. Неверный биом | BIOME_MISMATCH |
| Неверное здоровье | HEALTH_MISMATCH |
| Слишком ванильно | PERSONA_TOO_SOFT |
| Слишком грубо | PERSONA_TOO_ROUGH |
| Не выдумывай | HALLUCINATION |
| Ты повторяешься | REPETITION |
| Слишком длинный ответ | RESPONSE_LENGTH |
| Сейчас не время говорить | BAD_TIMING |
| Отсутствие замечаний | UNREVIEWED |

Молчание пользователя считать отсутствием возражений, но не подтверждённой положительной оценкой для обучения.

Подготовить возможность последующего подтверждения таких примеров.

Распознавание голоса на данном этапе не реализовывать. Принимать обратную связь в текстовом или структурированном формате.

## 7. Feedback Record

Каждая запись должна содержать:

- `feedback_id`
- `utterance_id`
- `session_id`
- `timestamp`
- `model_version`
- `adapter_version`
- `original_prompt`
- `assistant_response`
- `game_context`
- `feedback_text`
- `feedback_category`
- `feedback_label`
- `validation_status`
- `error_source`
- `training_status`

Пример входной записи:

```json
{
  "utterance_id": "martin-000124",
  "session_id": "game-session-001",
  "model_version": "Qwen3.5-4B",
  "adapter_version": "martin-v1.0",
  "original_prompt": "Текущий биом: Swamp. Прокомментируй обстановку.",
  "assistant_response": "Не люблю этот Чёрный лес.",
  "game_context": {
    "biome": "Swamp",
    "martin_health": 74,
    "player_health": 85
  },
  "feedback_text": "Плохой пример. Неверный биом.",
  "feedback_category": "BIOME_MISMATCH",
  "feedback_label": false,
  "validation_status": "PENDING",
  "error_source": "UNKNOWN",
  "training_status": "PENDING"
}
```

Использовать SQLite либо существующее локальное хранилище проекта.

Обеспечить сохранность данных между перезапусками приложения.

## 8. Dataset Validation

Перед включением записи в обучающий датасет проверять:

- Полноту игрового контекста.
- Наличие исходного запроса.
- Наличие ответа модели.
- Корректность оценки.
- Противоречия между телеметрией и замечанием.
- Точные дубликаты.
- Потенциальные семантические дубликаты.
- Баланс положительных и отрицательных примеров.
- Пересечения с существующими контрольными датасетами.
- Принадлежность ответа к указанной версии модели.

Различать источники ошибок:

```text
LLM_ERROR
TELEMETRY_ERROR
PROMPT_ERROR
STT_ERROR
TIMING_ERROR
UNKNOWN
```

Ошибки телеметрии, распознавания речи и внешней логики не должны автоматически становиться отрицательными примерами обучения LLM.

Записи с неопределённым источником ошибки помещать в карантин до проверки.

Не использовать LLM для валидации на текущем этапе.

## 9. KTO Dataset Builder

Подготовить экспорт датасета в JSONL, совместимый с Hugging Face TRL KTOTrainer.

Положительный пример:

```json
{
  "prompt": "Текущий биом: Swamp.",
  "completion": "Проклятое болото. Опять по колено в грязи.",
  "label": true
}
```

Отрицательный пример:

```json
{
  "prompt": "Текущий биом: Swamp.",
  "completion": "Не люблю этот Чёрный лес.",
  "label": false
}
```

Использовать полный исходный prompt, включая необходимый system context, а не только отдельные поля телеметрии.

Требования:

- Экспорт только проверенных записей.
- Воспроизводимое формирование датасетов.
- Разделение Train и Validation.
- Исключение утечки данных между Train, Validation и существующим Evaluation.
- Сохранение неизменяемого snapshot датасета.
- Подсчёт статистики.
- Версионирование.
- SHA-256 checksum.
- История использования примеров в обучающих циклах.

## 10. Training Scheduler

Подготовить три потенциальных механизма запуска:

1. Manual Trigger.
2. Dataset Threshold Trigger.
3. Scheduled Trigger.

Пример конфигурации:

```yaml
learning:
  enabled: false
  execution_mode: dry_run

  scheduler:
    enabled: false
    interval_days: 7
    minimum_new_samples: 100
    minimum_positive_samples: 30
    minimum_negative_samples: 30
    require_game_closed: true

  dataset:
    validation_ratio: 0.15
    accept_unreviewed: false
    deduplication: true

  training:
    backend: mock
    method: kto
    epochs: 1
    quantization: 4bit

  evaluation:
    backend: mock
    regression_check: true

  deployment:
    automatic_activation: false
    require_user_approval: true
    rollback_enabled: true
```

Пороговые значения являются конфигурируемыми начальными параметрами, а не доказанными оптимальными настройками обучения.

При отключённом scheduler автоматический запуск невозможен.

Системный планировщик задач Windows пока не подключать.

## 11. Learning Orchestrator

Реализовать конечный автомат состояний:

```text
DISABLED
IDLE
COLLECTING
DATASET_VALIDATION
DATASET_READY
TRAINING_QUEUED
TRAINING
EVALUATING
ACCEPTANCE_PENDING
COMPLETED
REJECTED
FAILED
```

Обеспечить:

- Контроль допустимых переходов.
- Запрет параллельных циклов обучения.
- Восстановление после аварийного завершения.
- Идемпотентность повторных операций.
- Уникальный идентификатор каждого цикла.
- Сохранение промежуточного состояния.
- Возможность отмены.
- Обработку исключений.
- Изоляцию результатов каждого запуска.

Не допускать перехода к фактическому обучению при использовании Mock Backend.

## 12. Training Backend

Определить абстрактный интерфейс:

```python
class TrainingBackend:
    def check_requirements(self):
        ...

    def prepare(self, dataset, config):
        ...

    def train(self, training_job):
        ...

    def get_status(self):
        ...

    def cancel(self):
        ...
```

Реализовать только:

```text
MockTrainingBackend
```

Mock Backend должен имитировать:

- Проверку требований.
- Подготовку обучающего задания.
- Успешное завершение обучения.
- Ошибку OOM.
- Прерывание обучения.
- Ошибку загрузки адаптера.
- Создание mock-артефакта.

Mock-артефакты должны быть явно маркированы и не должны содержать файлы, которые можно случайно загрузить как настоящий LoRA-адаптер.

Подготовить контракт будущего `KTOTrainingBackend`, но не реализовывать его подключение к реальной модели.

## 13. Future KTO Integration

Документировать требования для будущей интеграции:

- Hugging Face TRL KTOTrainer.
- Загрузка существующего Martin LoRA.
- Создание независимого обучаемого адаптера.
- Использование неизменяемой референсной версии модели.
- 4-bit quantization.
- Gradient accumulation.
- Gradient checkpointing.
- Контроль VRAM.
- Проверка совместимости Qwen3.5-4B.
- Сохранение исходного характера Мартина.
- Предотвращение catastrophic forgetting.

Подготовить интерфейс использования проверенных примеров предыдущего обучения для сохранения приобретённых навыков.

Не устанавливать новые ML-зависимости без необходимости.

## 14. Evaluation Pipeline

Подготовить интерфейс будущего Evaluation на основании существующего EVAL_PROTOCOL.

Основные категории:

- Persona consistency.
- Biome accuracy.
- Health awareness.
- Context understanding.
- Hallucinations.
- Roughness appropriateness.
- Response length.
- Repetition.
- Regression detection.

Реализовать `MockEvaluationBackend`.

Поддержать сценарии:

```text
QUALITY_IMPROVED
QUALITY_UNCHANGED
QUALITY_DEGRADED
EVALUATION_FAILED
```

Результаты Mock Evaluation не должны считаться реальным подтверждением качества модели.

Ни один mock-кандидат не может получить статус production-ready.

## 15. Model Registry

Подготовить управление версиями:

```text
Martin-v1.0         ACTIVE
Martin-v1.1-kto     CANDIDATE
Martin-v1.2-kto     REJECTED
```

Поддерживаемые операции:

- Register candidate.
- Compare versions.
- Reject candidate.
- Request approval.
- Simulate rollback.
- View version history.

Реестр на данном этапе должен работать с тестовыми метаданными, не изменяя реальные адаптеры.

Фактическая активация модели запрещена.

## 16. CLI Interface

Предусмотреть минимальный интерфейс командной строки.

Предлагаемые команды:

```powershell
python -m martin_learning status

python -m martin_learning feedback import

python -m martin_learning dataset validate

python -m martin_learning dataset export

python -m martin_learning cycle plan

python -m martin_learning cycle run --dry-run

python -m martin_learning cycle cancel

python -m martin_learning history

python -m martin_learning report
```

Адаптировать названия и структуру к существующим соглашениям проекта.

Создание отдельного GUI в рамках текущего задания не требуется.

## 17. Suggested Project Structure

```text
Martin-Model-Training/
├── martin_learning/
│   ├── __init__.py
│   ├── feedback.py
│   ├── storage.py
│   ├── schemas.py
│   ├── validator.py
│   ├── dataset_builder.py
│   ├── scheduler.py
│   ├── orchestrator.py
│   ├── registry.py
│   ├── reporting.py
│   ├── cli.py
│   └── backends/
│       ├── base.py
│       ├── mock_training.py
│       └── mock_evaluation.py
├── configs/
│   └── learning.yaml
├── tests/
│   └── learning/
├── docs/
│   └── MARTIN-KTO-06.md
└── outputs/
    └── learning/
```

Структура рекомендательная. Приоритет имеет существующая архитектура проекта.

## 18. Testing Requirements

Обязательные тестовые сценарии:

| ID | Scenario |
|---|---|
| T01 | Приём положительной оценки |
| T02 | Приём отрицательной оценки |
| T03 | Обработка молчания пользователя |
| T04 | Регистрация неверного биома |
| T05 | Исключение ошибки телеметрии |
| T06 | Обнаружение дубликатов |
| T07 | Экспорт KTO JSONL |
| T08 | Недостаточное количество примеров |
| T09 | Успешный Mock Training |
| T10 | Имитация OOM |
| T11 | Ухудшение Mock Evaluation |
| T12 | Имитация Rollback |
| T13 | Восстановление после перезапуска |
| T14 | Предотвращение параллельных циклов |
| T15 | Запрет обучения при отключённом функционале |
| T16 | Запрет автоматической активации модели |
| T17 | Сохранность существующих адаптеров |
| T18 | Повторный запуск без дублирования результатов |
| T19 | Исключение утечки Evaluation Dataset |
| T20 | Запрет активации Mock Adapter |

Все тесты должны выполняться без загрузки LLM, использования CUDA и подключения внешних сервисов.

Запустить существующие регрессионные тесты, Ruff и Bandit, если они доступны в проекте.

## 19. Acceptance Criteria

Задание считается выполненным, если:

- Реализован полный имитационный цикл самообучения.
- Система принимает пользовательскую обратную связь.
- Данные сохраняются между перезапусками.
- Формируется корректный KTO Dataset.
- Реализована валидация примеров.
- Работает планирование обучающих циклов.
- Реализовано управление состояниями.
- Работают Mock Training и Mock Evaluation.
- Реализовано версионирование кандидатов.
- Все обязательные тесты успешно пройдены.
- Функционал отключён по умолчанию.
- Реальная LLM не подключена.
- Существующие датасеты и адаптеры не изменены.
- Игровой проект не изменён.
- Подготовлена документация будущей интеграции.

## 20. Deliverables

Предоставить:

1. Исходный код модуля.
2. Конфигурационный файл.
3. Автоматические тесты.
4. Тестовый набор обратной связи.
5. Пример сформированного KTO Dataset.
6. Пример отчёта полного Dry Run.
7. Инструкцию по запуску.
8. Документ будущего подключения TRL KTOTrainer.
9. `MARTIN-KTO-06_REPORT.md`.

Итоговый отчёт должен содержать:

- Implemented functionality.
- Modified files.
- Test results.
- Known limitations.
- Integration requirements.
- Security and regression risks.
- Recommended next steps.

Итоговый статус:

```text
READY FOR INTEGRATION REVIEW
READY WITH CONDITIONS
NOT READY
```

Краткое Summary предоставить на русском языке.

Технический отчёт — на английском языке.

Не выполнять автоматический commit, merge или подключение к рабочей модели.

Окончательное принятие результата осуществляется пользователем.
