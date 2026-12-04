# DocuMind

Локальное веб-приложение для ответов на вопросы по технической документации (RAG).
Требования — в [`SPEC.md`](./SPEC.md), план реализации — в [`docs/plan/ru/00-overview.md`](./docs/plan/ru/00-overview.md).

Текущее состояние: **фаза 4 (Retrieval)** — каталог и источники работают, добавленные
URL/PDF/Markdown индексируются в фоне через реальную модель
`intfloat/multilingual-e5-small` (384 измерения, `sentence-transformers`), а
`RetrievalService` ищет по pgvector строго в пределах выбранной технологии и активных
версий индекса. Ответы по документации (LLM) появятся в фазе 5.

> После обновления на фазу 4 миграция `0004_embedding_dimension` удаляет старые
> fake-векторы и переводит все источники в `pending`. Это ожидаемо: **все источники
> нужно переиндексировать** (см. ниже).

## Быстрый старт

```bash
cp .env.example .env      # при необходимости измените значения
docker compose up --build
```

- Frontend: http://localhost:5173
- Backend health: http://localhost:8000/api/v1/health
- PostgreSQL: `localhost:5432` (pgvector)

Остановить: `docker compose down`. Удалить данные: `docker compose down -v`.

### Переиндексация после миграции

Миграция фазы 4 намеренно удаляет `document_chunks` и `index_versions` и сбрасывает
`sources` в `pending`, потому что векторы старой модели несовместимы с 384 измерениями.
Технологии, источники и загруженные файлы сохраняются. После `docker compose up --build`
запустите переиндексацию каждого источника:

```bash
# список источников технологии
curl http://localhost:8000/api/v1/technologies/<technology_id>/sources

# ручная переиндексация источника
curl -X POST http://localhost:8000/api/v1/sources/<source_id>/reindex
```

Веса модели скачиваются при первой индексации и кэшируются в volume `model-cache`
(`HF_HOME=/app/.cache/huggingface`), поэтому повторный запуск не скачивает их снова.
В образ веса не запекаются.

## Структура

```text
backend/    FastAPI: app/api, app/application, app/domain, app/infrastructure
frontend/   React + TypeScript + Vite (strict)
db/init/    Скрипты инициализации PostgreSQL (тестовая БД)
docs/       План фаз и реестр решений (docs/decisions.md)
```

## Разработка без Docker

Требуются те же версии, что в образе и CI: **Python 3.13** и **Node.js 22**.

Backend:

```bash
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
docker compose up -d db                            # только БД
export DATABASE_URL=postgresql+asyncpg://documind:change-me@localhost:5432/documind
alembic upgrade head
uvicorn app.main:app --reload
```

В PowerShell переменные окружения задаются иначе:
`$env:DATABASE_URL = "postgresql+asyncpg://documind:change-me@localhost:5432/documind"`.

Frontend:

```bash
cd frontend
npm install
npm run dev        # прокси /api -> http://localhost:8000
```

## Проверки

```bash
# backend
cd backend
ruff check . && ruff format --check .
mypy app tests
pytest -m "not integration and not slow"   # без БД и без скачивания весов
TEST_DATABASE_URL=postgresql+asyncpg://documind:change-me@localhost:5432/documind_test \
  pytest -m "integration and not slow"     # нужна запущенная БД

# отдельно: реальная embedding-модель (нужны веса; не входит в обычный прогон)
RUN_MODEL_TESTS=1 pytest -m model
# полностью offline, если веса уже лежат в локальном каталоге:
# EMBEDDING_MODEL_PATH=/path/to/model_dir RUN_MODEL_TESTS=1 HF_HUB_OFFLINE=1 pytest -m model

# frontend
cd frontend
npm run lint && npm run format:check && npm run typecheck && npm run test
```

Те же проверки выполняет CI (`.github/workflows/ci.yml`); тест с реальной моделью в CI
не запускается и сеть для скачивания весов ему не нужна.

Если локальная PostgreSQL доступна, перед прогоном примените миграции
(`alembic upgrade head`): иначе startup-проверка размерности `document_chunks.embedding`
завершится ошибкой `EMBEDDING_PROVIDER_ERROR`. В CI unit-job базы нет, и проверка
пропускается.

Для локального запуска без Docker кэш весов по умолчанию лежит в
`~/.cache/huggingface`. Чтобы переиспользовать отдельный каталог, задайте
`EMBEDDING_CACHE_DIR` или `HF_HOME`.

pre-commit хуки (нужны установленные `ruff`, `npm`):

```bash
pip install pre-commit
pre-commit install
pre-commit run --all-files
```

## Правила

- Секреты — только в переменных окружения (`.env`, не коммитится).
- Ошибки API — единый формат `{"error": {"code", "message"}}`.
- История чатов не сохраняется; тела запросов не логируются.
- Источник истины по требованиям — `SPEC.md`; принятые решения и предположения —
  [`docs/decisions.md`](./docs/decisions.md).
