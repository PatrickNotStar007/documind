# Архитектура DocuMind

Документ описывает, как устроен код и поток данных в текущей реализации. Источник
требований — [`SPEC.md`](../SPEC.md) (разделы 6–8); принятые решения и ограничения —
[`decisions.md`](./decisions.md).

## 1. Слои

Backend — модульный монолит. Зависимости направлены внутрь: `api` → `application` →
`domain`; `infrastructure` реализует порты `domain` и подключается в `main.py`.
Бизнес-логика не импортирует FastAPI, SQLAlchemy, httpx, SDK провайдеров и pgvector.

| Слой | Каталог | Что содержит | Чего не содержит |
|---|---|---|---|
| Domain | `backend/app/domain/` | сущности (`entities.py`), value objects (`values.py`), правила загрузок (`documents.py`), каталог ошибок (`errors.py`), протоколы портов (`llm.py`, `ingestion.py`, `repositories.py`, `retrieval.py`, `storage.py`), промпт-независимые константы ответа (`answering.py`) | HTTP, SQL, SDK, сессий БД |
| Application | `backend/app/application/` | use cases: каталог, источники, индексация, retrieval, answering; построение grounded-промпта, валидация цитат | HTTP-статусов, SQL-запросов, конкретных провайдеров |
| Infrastructure | `backend/app/infrastructure/` | SQLAlchemy-модели и репозитории, Alembic-миграции, crawler и SSRF, парсеры, chunker, embedding/LLM-адаптеры, файловое хранилище, конфигурация, rate limiter, seed | правил продукта, которые должны быть в domain/application |
| API | `backend/app/api/` | роутеры `/api/v1`, Pydantic-схемы, зависимости, middleware, маппинг ошибок в HTTP | бизнес-логики ingestion/retrieval |

Точка сборки — `backend/app/main.py`: `create_app()` создаёт engine, сессии, сервисы,
провайдеров и подключает роутер. Всё создаётся в `lifespan`, поэтому тесты могут
подставить свои настройки и тестовую БД.

## 2. Поток ingestion

```text
POST /technologies/{id}/sources/url | /upload
        │
        ▼
Source (pending)  ──BackgroundTasks──►  IndexingService
                                          │
                   begin_indexing ────────┤ index_versions: staging, source: processing
                                          ▼
                              SourceLoader (web / pdf / markdown)
                                          │  Crawler + SSRF guard + parser
                                          ▼
                                  ParsedDocument (blocks)
                                          │
                                     TextChunker
                                          ▼
                                  ChunkDraft[] (+ metadata)
                                          │
                                 EmbeddingProvider (batches)
                                          ▼
                       document_chunks → activate в одной транзакции
                                          │
             старая active → superseded, новая → active, source → ready
                                          │  (superseded-версии и их чанки удаляются)
                                          ▼
                                    ready / failed
```

Ключевые свойства:

- индексация версионируется: `staging → active`, ошибка → `failed` с `error_message`;
- новая версия становится `active` только после полной записи чанков; неудачная
  переиндексация не удаляет предыдущую активную версию (FR-05);
- одновременно для источника выполняется только одна индексация (`source.status =
  processing`, повторный `begin_indexing` → `400 INVALID_INPUT`);
- при рестарте `recover_interrupted_indexing` переводит оставшиеся `staging` в `failed`,
  а `processing` — в `ready` (если есть активный индекс) или `failed`;
- `INDEXING_ENABLED=false` оставляет новые источники в `pending` и отклоняет Re-index;
- веб-источник обходится только по домену стартового URL, с лимитами глубины/страниц/
  размера/паузы и проверкой `robots.txt`; содержимое страницы не исполняется;
- PDF и Markdown читаются из локального файла `<UPLOAD_DIR>/<source_id>.<ext>`.

Подробности безопасности — [`security.md`](./security.md).

## 3. Поток ответа

```text
POST /api/v1/answers {technology_id, question}
        │
        ▼
technology lookup (404 для неизвестной)
        │
        ▼
RetrievalService.search
  ├─ active_embedding_models(technology_id)      нет активных индексов → 409 NO_INDEXED_DOCUMENTS
  ├─ модели != текущая модель провайдера?        → 502 EMBEDDING_PROVIDER_ERROR (нужен re-index)
  ├─ embed_query (query-prefix модели)
  └─ SQL: document_chunks JOIN sources JOIN index_versions(status=active)
           WHERE technology_id = :id
           ORDER BY embedding <=> :query LIMIT top_k
           score = 1 - distance, отсечение по RETRIEVAL_MIN_SCORE
        │
        ▼
пустой результат → 200 {insufficient_context: true}, LLM не вызывается
        │
        ▼
build_grounded_prompt
  ├─ system prompt: grounded-правила, запрет общих знаний и URL, недоверенные данные
  └─ user prompt: технология, вопрос, фрагменты C1..Cn в маркерах UNTRUSTED_DOCUMENT
        │
        ▼
LLMProvider.generate (таймаут LLM_REQUEST_TIMEOUT_SECONDS)
        │  невалидный JSON → одна повторная генерация
        ▼
parse_model_answer (Pydantic strict)
        │
        ▼
валидация:
  ├─ пустой answer / утечка system prompt → insufficient_context
  ├─ цитаты: только alias C1..Cn из текущего retrieval, остальное отбрасывается
  ├─ нет валидной цитаты → insufficient_context
  └─ sufficient=false + answer → частичный ответ + limitations
        │
        ▼
sources собираются из RetrievedChunk (БД), не из текста модели
```

Retrieval всегда фильтруется по `technology_id` и `status='active'` у версии индекса.
`sources.status` намеренно не используется: во время переиндексации источник находится в
`processing`, но прежняя активная версия продолжает отвечать.

## 4. Данные

Схема создаётся миграциями Alembic (`backend/app/infrastructure/migrations/versions/`):

| Миграция | Что делает |
|---|---|
| `0001_enable_pgvector` | `CREATE EXTENSION vector` |
| `0002_catalog_and_sources` | таблицы `technologies`, `sources`, `index_versions`, `document_chunks`; enum-типы; индексы |
| `0003_single_active_index` | partial unique index: одна `active`-версия на источник |
| `0004_embedding_dimension` | сбрасывает индексы и пересоздаёт `document_chunks.embedding` как `vector(384)` |
| `0005_chunk_embedding_hnsw` | HNSW-индекс по `embedding vector_cosine_ops` |

| Таблица | Назначение |
|---|---|
| `technologies` | каталог: `id`, `name`, `slug` (unique), `description` |
| `sources` | источник технологии: тип (`web`/`pdf`/`markdown`), URL/имя файла, статус, `active_index_version_id` |
| `index_versions` | версия индекса: `staging`/`active`/`failed`/`superseded`, `embedding_model`, `chunk_count`, `error_message` |
| `document_chunks` | чанк: `source_id`, `index_version_id`, `technology_id`, `chunk_index`, `content`, `embedding`, `metadata` JSONB |

Таблиц истории чатов нет (FR-11). Ограничение `(index_version_id, chunk_index)` не
допускает дубликатов чанков внутри версии.

## 5. API

Все маршруты — под `/api/v1`; ошибки — единый конверт `{"error": {"code", "message"}}`.

| Метод и путь | Назначение |
|---|---|
| `GET /health` | проверка БД и версия; `503 DATABASE_ERROR` при недоступной БД |
| `GET /technologies` | каталог |
| `POST /technologies` | создать технологию (`name`, `slug`, `description`) |
| `GET /technologies/{id}/sources` | источники технологии со статусами |
| `POST /technologies/{id}/sources/url` | добавить веб-источник, индексация в фоне |
| `POST /technologies/{id}/sources/upload` | загрузить PDF/Markdown (multipart), индексация в фоне |
| `GET /sources/{id}` | метаданные и статус источника |
| `POST /sources/{id}/reindex` | ручная переиндексация, `202` + id версии |
| `POST /answers` | независимый вопрос-ответ |

Ограничения запросов: тело запроса ≤ `MAX_REQUEST_BODY_BYTES` (413), лимиты на
добавление источников и Re-index (429), длина вопроса ≤ 2000 символов (400).

## 6. Frontend

Один экран (`frontend/src/App.tsx`), без роутера и постоянного хранилища:

| Файл | Роль |
|---|---|
| `components/TechnologyPicker.tsx` | выбор технологии, состояния загрузки/пустого каталога/ошибки |
| `components/QuestionForm.tsx` | ввод вопроса и отправка |
| `components/AnswerPanel.tsx` | состояния initial/loading/answer/partial/insufficient/no-indexed/error |
| `components/CitationList.tsx` | цитаты: заголовок, безопасная ссылка, страница, фрагмент |
| `components/SourceManager.tsx` | добавление URL/файла, статусы, polling, Re-index |
| `hooks/useCatalog.ts`, `hooks/useSources.ts` | загрузка каталога и источников, отмена устаревших ответов |
| `api/` | типизированный HTTP-клиент и безопасные сообщения об ошибках |

Состояние живёт только в React state: после обновления страницы история исчезает.
Ответ и цитаты рендерятся как текст; HTML из документации и модели не исполняется.

## 7. Запуск и окружение

`docker-compose.yml` поднимает три сервиса:

- `db` — `pgvector/pgvector:pg16`, том `db-data`, скрипты `db/init` при первой
  инициализации;
- `backend` — `python:3.13-slim` + `libgomp1` (для torch), entrypoint применяет
  `alembic upgrade head` и запускает uvicorn; тома `uploads-data` и `model-cache`
  (`HF_HOME`), healthcheck через `/api/v1/health`;
- `frontend` — `node:22-alpine`, Vite dev server с прокси `/api` → `http://backend:8000`.

Настройки читаются из переменных окружения (`.env`) через
`app/infrastructure/config.py`. Список и назначение переменных — в
[`.env.example`](../.env.example). Проверка размерности столбца pgvector выполняется на
старте и падает с `EMBEDDING_PROVIDER_ERROR` при несовпадении.

## 8. Где что менять

| Задача | Файлы |
|---|---|
| Правило предметной области | `app/domain/` + unit-тест |
| Новый use case | `app/application/` + порт в `domain/` |
| Новый провайдер LLM/embeddings | `app/infrastructure/` + `build_*` + [`adding-a-provider.md`](./adding-a-provider.md) |
| Новый endpoint | `app/api/v1/routes/` + схема + тест |
| Изменение схемы БД | новая миграция Alembic |
| Технология каталога | `backend/seed/technologies.json` или `POST /technologies` |
| UI | `frontend/src/` |

Тесты и их запуск описаны в [`testing.md`](./testing.md).
