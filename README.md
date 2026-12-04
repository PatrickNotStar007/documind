# DocuMind

Локальное веб-приложение для ответов на вопросы по технической документации (RAG).
Требования — в [`SPEC.md`](./SPEC.md), план реализации — в [`docs/plan/ru/00-overview.md`](./docs/plan/ru/00-overview.md).

Текущее состояние: **фаза 3 (Ingestion)** — каталог и источники работают, добавленные
URL/PDF/Markdown индексируются в фоне: SSRF-защищённый crawler, парсеры, chunking,
`FakeEmbeddingProvider` и версионированный индекс в PostgreSQL/pgvector. Реальный
embedding-провайдер и ответы по документации появятся в следующих фазах.

## Быстрый старт

```bash
cp .env.example .env      # при необходимости измените значения
docker compose up --build
```

- Frontend: http://localhost:5173
- Backend health: http://localhost:8000/api/v1/health
- PostgreSQL: `localhost:5432` (pgvector)

Остановить: `docker compose down`. Удалить данные: `docker compose down -v`.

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
pytest -m "not integration"        # без БД
TEST_DATABASE_URL=postgresql+asyncpg://documind:change-me@localhost:5432/documind_test \
  pytest -m integration            # нужна запущенная БД

# frontend
cd frontend
npm run lint && npm run format:check && npm run typecheck && npm run test
```

Те же проверки выполняет CI (`.github/workflows/ci.yml`).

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
