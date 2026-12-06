# Тестирование

Проверки разделены на быстрые unit-тесты, интеграционные тесты с PostgreSQL/pgvector,
детерминированный eval-набор и опциональные тесты с реальной embedding-моделью. Обычный
прогон не требует сети, платных вызовов и скачивания весов.

## 1. Подготовка

Требования: Python 3.13, Node.js 22, PostgreSQL 16 с pgvector (проще всего — сервис `db`
из `docker-compose.yml`).

```bash
# backend
cd backend
python -m venv .venv
. .venv/bin/activate                  # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

# база для интеграционных тестов
docker compose up -d db               # из корня репозитория
alembic upgrade head
```

`TEST_DATABASE_URL` по умолчанию —
`postgresql+asyncpg://documind:documind@localhost:5432/documind_test`; значение из `.env`
переопределяет его. База `documind_test` и расширение `vector` создаются скриптом
`db/init/01-create-test-db.sql` при первой инициализации тома `db-data`.

## 2. Backend: линтеры и типы

```bash
cd backend
ruff check .
ruff format --check .
mypy app tests
```

Конфигурация — `backend/pyproject.toml`. Миграции Alembic исключены из mypy; для тестов
разрешены `assert` (правило `S101`).

## 3. Backend: unit-тесты

```bash
cd backend
pytest -m "not integration and not slow and not eval"
```

Что покрыто: валидация URL и SSRF-guard, парсеры PDF/Markdown/HTML, chunking и метаданные,
фильтрация retrieval по технологии и активной версии, grounded-промпт, валидация цитат,
ошибки провайдеров, rate limiter, лимиты загрузок, prompt-injection, отсутствие истории.

Тесты используют `FakeEmbeddingProvider` и `FakeLLMProvider`, не ходят в сеть и не
обращаются к рабочей БД. Тесты, которым нужна БД, помечены `integration` и пропускаются
без неё (в CI — падают, чтобы не скрыть проблему).

## 4. Backend: интеграционные тесты

```bash
cd backend
TEST_DATABASE_URL=postgresql+asyncpg://documind:change-me@localhost:5432/documind_test \
  pytest -m "integration and not slow"
```

Фикстура `migrated_database` один раз применяет миграции к тестовой БД и очищает таблицы
между тестами. Проверяются: `pending → processing → ready`, активация версии, отсутствие
дубликатов чанков, сохранение прежней активной версии при неудачной переиндексации,
восстановление после рестарта, изоляция технологий, `NO_INDEXED_DOCUMENTS`, citation-
метаданные, HNSW-индекс и API-контракты.

## 5. Eval-набор

Детерминированный набор из `backend/tests/evaluation/eval_set.json` (8 кейсов в 5
категориях) проверяет механику answer pipeline: полный ответ, частичный ответ, отсутствие
ответа, вопрос о другой технологии, prompt-injection.

```bash
cd backend
python -m scripts.run_eval      # метрики по категориям, ненулевой exit code при провале
pytest -m eval                  # те же кейсы как pytest
```

Harness (`tests/evaluation/harness.py`) запускает настоящие `RetrievalService` и
`AnswerService` с in-memory store, фиксированными векторами и scripted LLM. Он не
оценивает качество реальной модели — только инварианты: цитаты принадлежат retrieval,
данные другой технологии не попадают в ответ, без контекста система отказывает.

## 6. Тесты с реальной embedding-моделью (опционально)

```bash
cd backend
RUN_MODEL_TESTS=1 pytest -m model
# полностью offline, если веса уже в локальном каталоге:
EMBEDDING_MODEL_PATH=/path/to/model_dir RUN_MODEL_TESTS=1 HF_HUB_OFFLINE=1 pytest -m model
```

Маркер `model` исключён из CI и обычного прогона: тест требует весов
`intfloat/multilingual-e5-small` (384). Без `RUN_MODEL_TESTS=1` он пропускается.

## 7. Калибровка retrieval (вручную, нужна реальная модель)

Скрипт перебирает chunk size/overlap на `tests/evaluation/calibration_corpus.json` и
печатает R@K, MRR, min positive/max negative и TPR/FPR для порога. Результаты и выбранные
значения зафиксированы в [`decisions.md`](./decisions.md) §14.6. Калибровка требует
загруженной модели; в обычных тестах не запускается.

Рекомендуемый запуск — в образе backend с уже скачанным томом `model-cache`:

```bash
docker run --rm -v <repo>:/repo -w /repo/backend \
  -v documind_model-cache:/app/.cache/huggingface \
  -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
  --entrypoint python documind-backend -m tests.evaluation.calibrate
```

На хосте с установленными зависимостями и доступными весами:

```bash
cd backend
python -m tests.evaluation.calibrate --details
```

Параметры: `--corpus`, `--root`, `--model`, `--dimension`, `--json`, `--details`.

## 8. Frontend

```bash
cd frontend
npm ci
npm run lint
npm run format:check
npm run typecheck
npm run test          # vitest, 40+ компонентных тестов
npm run build         # production-сборка Vite
```

Тесты используют `vitest`, Testing Library и jsdom; сеть не нужна. Backend в тестах
подменяется моками по контракту API.

## 9. CI

`.github/workflows/ci.yml` выполняет:

| Job | Что делает |
|---|---|
| `backend` | `ruff`, `ruff format --check`, `mypy`, unit-тесты, `python -m scripts.run_eval` |
| `backend-integration` | PostgreSQL 16 + pgvector, миграции, `pytest -m "integration and not slow"` |
| `secrets` | `gitleaks` по истории репозитория |
| `frontend` | `npm ci`, lint, format, typecheck, vitest, build |

Тест с реальной моделью в CI не входит и сеть ему не нужна.

## 10. Pre-commit

```bash
pip install pre-commit
pre-commit install
pre-commit run --all-files
```

Хуки: базовые проверки файлов, `ruff`/`ruff format` для backend и frontend-задачи через
`scripts/frontend_task.py` (кросс-платформенный запуск npm).

## 11. Что не покрыто тестами

- реальный браузерный e2e против запущенного backend (проверка вручную);
- качество ответов реального LLM и prompt-injection на реальной модели;
- сборка и запуск Docker-образов в CI (проверяется локально/вручную);
- axe/контраст и другие автоматические проверки доступности.

Актуальный статус прогонов и известные ограничения — в [`decisions.md`](./decisions.md).
