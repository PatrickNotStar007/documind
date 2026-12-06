# Реестр решений и предположений

Источник требований — `SPEC.md`. Этот файл фиксирует: (1) открытые решения из раздела 15
спецификации и (2) решения, принятые в ходе реализации. Всё, что помечено как
**предположение**, не является согласованным продуктовым требованием и должно оставаться
конфигурируемым.

## 1. Открытые решения (перенос раздела 15 SPEC.md)

Следующие пункты не были согласованы в discovery. Они должны оставаться
конфигурируемыми либо выноситься на отдельное согласование.

| № | Решение | Текущее значение | Где задаётся |
|---|---------|-------------------|--------------|
| 1 | Конкретный LLM-провайдер для MVP | **решено после фазы 5:** DeepSeek API, модель `deepseek-flash`; см. §12 | `LLM_PROVIDER`, `DEEPSEEK_API_KEY`, `DEEPSEEK_BASE_URL`, `DEEPSEEK_MODEL` |
| 2 | Конкретная embedding-модель и провайдер | **решено в фазе 4:** `intfloat/multilingual-e5-small`, 384, MIT; рантайм `sentence-transformers` | `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_DIM` |
| 3 | LangChain или собственная лёгкая RAG-реализация | **решено:** собственные протоколы `domain/llm.py` и `domain/ingestion.py`; LangChain не добавлялся | код; настройки не требуются |
| 4 | Точный набор предустановленных технологий | **согласован в фазе 2:** Python, FastAPI, PostgreSQL, React, TypeScript, Docker, SQLAlchemy (Kubernetes исключён); идемпотентный seed по `slug` | `backend/seed/technologies.json`, `SEED_TECHNOLOGIES_PATH`; пользовательские — `POST /api/v1/technologies` |
| 5 | Ограничения crawler: домены, глубина, страницы, robots.txt | только домен стартового URL; глубина 2; 100 страниц; 5 МиБ/страница; 20 МиБ извлечённого текста; timeout 15 с; пауза 1 с; 5 redirects; `robots.txt` учитывается | `CRAWLER_MAX_DEPTH`, `CRAWLER_MAX_PAGES`, `CRAWLER_MAX_PAGE_BYTES`, `CRAWLER_MAX_EXTRACTED_TEXT_BYTES`, `CRAWLER_REQUEST_TIMEOUT_SECONDS`, `CRAWLER_REQUEST_DELAY_SECONDS`, `CRAWLER_MAX_REDIRECTS`, `CRAWLER_RESPECT_ROBOTS_TXT` |
| 6 | Максимальный размер PDF/Markdown и лимит страниц | PDF 20 МиБ, 300 страниц, 10 МиБ извлечённого текста; Markdown 2 МиБ; тело запроса 25 МиБ | `UPLOAD_MAX_PDF_BYTES`, `UPLOAD_MAX_PDF_PAGES`, `UPLOAD_MAX_PDF_TEXT_BYTES`, `UPLOAD_MAX_MARKDOWN_BYTES`, `MAX_REQUEST_BODY_BYTES` |
| 7 | Chunk size, overlap, top-K, retrieval threshold | chunk size/overlap 400/80 и top-K 6 подтверждены калибровкой фазы 7; `RETRIEVAL_MIN_SCORE=0.78` калиброван на документации проекта, но не является классификатором достаточности | `CHUNK_SIZE_TOKENS`, `CHUNK_OVERLAP_TOKENS`, `RETRIEVAL_TOP_K`, `RETRIEVAL_MIN_SCORE` |
| 8 | Нужен ли потоковый вывод ответа | нет: ответ возвращается целиком; адаптер отправляет `stream=false` | не конфигурируется (меняется в адаптере) |
| 9 | Нужна ли отмена долгой индексации | нет: отмены и прогресса нет; прерванная индексация восстанавливается при рестарте | не конфигурируется |
| 10 | Нужна ли аутентификация при локальном использовании | нет: локальный однопользовательский режим | не конфигурируется |
| 11 | Требуемые SLA и целевой объём документации | не определены; ориентир — один локальный пользователь и умеренный корпус | не конфигурируется |
| 12 | Поддержка JavaScript-rendered документации | нет: crawler не исполняет JS, такой источник завершается `DOCUMENT_PARSE_FAILED` | не конфигурируется |

Не блокировать разработку из-за этих пунктов, пока решение остаётся конфигурируемым и
безопасным по умолчанию.

## 2. Решения, принятые в фазе 1 (Foundation)

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Доступ к БД | Асинхронный: SQLAlchemy 2.0 + `asyncpg` | FastAPI работает асинхронно, ingestion и retrieval — I/O-bound; один стиль доступа во всех слоях |
| Миграции | Alembic; применяются автоматически в entrypoint backend-контейнера (`alembic upgrade head`) | NFR-01: запуск одной командой |
| Управление зависимостями | Backend: `pip` + `backend/requirements.txt` и `backend/requirements-dev.txt`; `pyproject.toml` — только конфигурация инструментов. Frontend: `package-lock.json` в репозитории, установка через `npm ci` | Меньше слоёв, чем poetry/uv; лок-файл фиксирует дерево npm-зависимостей в Docker и CI |
| Версия Python | 3.13: локальный venv, образ `python:3.13-slim`, CI | Единственная версия, установленная на машине разработчика; локальные прогоны, CI и образ совпадают, расхождения версий нет |
| Тестовая БД | Отдельная база `documind_test` в том же контейнере `db`, создаётся скриптом `db/init/01-create-test-db.sql`; URL — `TEST_DATABASE_URL` | Позволяет не смешивать тестовые и рабочие данные; альтернатива (отдельный контейнер) дороже для локального запуска |
| Каталог кодов ошибок | `enum ErrorCode` в `app/domain/errors.py`; маппинг код → HTTP-статус в `app/api/errors.py` | Domain не знает про HTTP; API не содержит бизнес-логику |
| Коды для 404/405 | Отдаются как `INVALID_INPUT` | В каталоге раздела 11 SPEC нет `NOT_FOUND`; не расширяем каталог самовольно |
| `INSUFFICIENT_CONTEXT` в HTTP-ошибках | Статус `422`, только для запроса, который технически нельзя обработать | SPEC §9: недостаток контекста — штатный ответ `200` с `insufficient_context: true`; маппинг нужен лишь для полноты каталога кодов |
| Формат `/health` | `200 {"status":"ok","database":"ok","version":...}`; при недоступной БД — `503` с общим конвертом `{"error":{"code":"DATABASE_ERROR",...}}` | Один формат ошибок для всех ответов; docker healthcheck проверяет статус-код |
| Размерность вектора | `EMBEDDING_DIM` в конфигурации, передаётся в Alembic через `config.attributes["embedding_dim"]` | Таблица чанков появляется в фазе 3; сейчас фиксируется только расширение `vector`. Смена модели потребует полной переиндексации (SPEC 7.2) |
| Frontend в compose | Vite dev-server с прокси `/api` → `http://backend:8000`; исходники копируются в образ, поэтому после правок нужен `docker compose up --build` (bind-mount не используется) | Для локального MVP достаточно предсказуемой сборки образа; живой reload — через `npm run dev` на хосте. Production-сборка — вне фазы 1 |
| Логирование | Access log включён; тела запросов и ответов не логируются | FR-11: не сохранять полные вопросы/ответы по умолчанию |

## 3. Явные предположения (не требования)

- Порт `5173` для frontend и `8000` для backend выбраны как дефолты Vite/uvicorn и
  переопределяются через `FRONTEND_PORT` / `BACKEND_PORT` (порт БД — `POSTGRES_PORT`).
- Значения `CRAWLER_*`, `UPLOAD_*`, `CHUNK_*`, `RETRIEVAL_*` взяты из
  `docs/plan/ru/00-overview.md` как безопасные стартовые значения и подлежат проверке
  на реальных документах.
- `EMBEDDING_DIM=1536` был плейсхолдером фаз 1–3; в фазе 4 заменён реальной моделью
  `intfloat/multilingual-e5-small` (384) и миграцией `0004_embedding_dimension`.
- Локальный `docker compose` предполагает одного пользователя и отсутствие аутентификации.

## 4. Открытые пункты после фазы 1

- Пины Python-зависимостей проверены установкой в `backend/.venv` (Python 3.13): ruff,
  mypy и тесты проходят.
- `EMBEDDING_DIM` задаёт размерность столбца `document_chunks.embedding` в миграции
  `0002` (фаза 2); при смене размерности нужна новая миграция и полная переиндексация.

## 5. Решения, принятые в фазе 2 (Catalog & Sources)

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Схема БД | Миграция `0002_catalog_and_sources`: `technologies`, `sources`, `index_versions`, `document_chunks`; нативные PostgreSQL enum `source_type`, `source_status`, `index_version_status` | SPEC §8; нативные enum проверяют значения на уровне БД |
| Циклический внешний ключ | `sources.active_index_version_id` → `index_versions.id` добавляется отдельным `ALTER TABLE`, в моделях — `use_alter=True` | `sources` и `index_versions` ссылаются друг на друга |
| UUID | `gen_random_uuid()` как server_default, id также генерируется в домене | id нужен до записи в БД (имя файла на диске) |
| Индексы | `sources.technology_id`, `index_versions.source_id`, `document_chunks.{source_id, technology_id, index_version_id}` | Шаг 1 фазы 2 |
| Уникальность | `technologies.slug`; `document_chunks(index_version_id, chunk_index)` | SPEC §8 |
| Вектор | Собственный тип `Vector` (SQLAlchemy `UserDefinedType`), DDL `vector(EMBEDDING_DIM)`; размерность берётся из `EMBEDDING_DIM` при миграции | В фазе 2 столбец только создаётся; адаптер pgvector и операторы — фаза 4 |
| `document_chunks.embedding` | `NOT NULL` | Чанк без вектора не участвует в retrieval; вставка чанков появится в фазе 3 |
| Транзакции | Сессия — на запрос; каждый метод записи репозитория коммитит одну строку | В фазе 2 один use case = одна запись. Для атомарной переиндексации в фазе 3 понадобится общая транзакция — зафиксировано как долг |
| Доменный слой | `Technology`, `Source`, `SourceType`/`SourceStatus`/`IndexVersionStatus`, VO `Slug` и `DocumentationUrl`, правила загрузок в `domain/documents.py` | Валидация не зависит от FastAPI и SQLAlchemy |
| Ограничения значений | slug ≤ 64, name ≤ 200, description ≤ 2000, URL ≤ 2048, title ≤ 300, file_name ≤ 255 | Предположение реализации: в SPEC границы не заданы; меняется без миграции |
| Пустой каталог | `GET /api/v1/technologies` отвечает `200 []` | Валидный ответ; состояние «нет технологий» в UI — фаза 6 |
| Ошибки 404 | Неизвестная технология/источник → `404` с кодом `INVALID_INPUT` | В каталоге раздела 11 SPEC нет `NOT_FOUND`; каталог не расширяем (как в фазе 1) |
| Дубликат slug | `400 INVALID_INPUT`: проверка в use case плюс перехват `IntegrityError` | Отдельного кода конфликта в SPEC нет |
| Seed-каталог | `backend/seed/technologies.json`, 7 технологий: Python, FastAPI, PostgreSQL, React, TypeScript, Docker, SQLAlchemy. Список согласован с пользователем, Kubernetes исключён | Открытое решение №4; загрузка идемпотентна по slug |
| Момент seed | При старте приложения в lifespan, после миграций (entrypoint) | NFR-01: один `docker compose up`. Ошибка чтения seed или недоступная БД логируются, приложение работает с пустым каталогом |
| Заголовок источника | Для web — `host + path` без схемы, для файла — санитизированное имя; в фазе 3 заменяется реальным `<title>` | SPEC FR-03: заголовок страницы известен только после извлечения |
| Хранение файлов | `<UPLOAD_DIR>/<source_id>.<ext>`; имя строится из UUID источника, `UPLOAD_DIR` по умолчанию `data/uploads`, в compose — volume `uploads-data` | Имя не зависит от ввода пользователя (нет path traversal); путь детерминирован, отдельный столбец не нужен |
| Очистка файлов | Автоудаления нет; при ошибке вставки источника сохранённый файл удаляется. Файл живёт до удаления источника, а удаление источников появится вне MVP | Согласовано с пользователем: файл — источник истины для ручного Re-index (FR-05), поэтому удалять его после индексации нельзя |
| Лимит HTTP-тела | Ограничение размера тела запроса отложено до фазы 7; в фазе 2 действует лимит `UPLOAD_*` при чтении файла с обрывом | Согласовано с пользователем: надёжное потоковое ограничение — задача Hardening |
| Валидация загрузок | Расширение + сигнатура `%PDF-` для PDF, декодируемый UTF-8 для Markdown, пустые/пробельные файлы отклоняются; лимиты из `UPLOAD_*`, чтение потоком с обрывом при превышении | Шаг 6 фазы 2 |
| SSRF | В фазе 2 проверяется только схема `http`/`https`; полный guard — фаза 3, до первого сетевого запроса | Порядок зафиксирован в `docs/plan/ru/00-overview.md` |
| Ошибки БД | Необработанный `SQLAlchemyError` → `503` с кодом `DATABASE_ERROR` в общем обработчике | SPEC §11, NFR-02: ошибки БД отдельная категория; драйверные детали не уходят клиенту |
| `python-multipart` | Добавлен в `backend/requirements.txt` | Без него FastAPI не регистрирует multipart-эндпоинт |

## 6. Открытые пункты после фазы 2

- Seed применяется только при старте: если БД была недоступна, каталог останется пустым
  до перезапуска backend (ручной команды seed пока нет).
- Частичная уникальность «одна активная версия на источник» не заведена: решение
  отложено до фазы 3, где появится переключение версий.
- Смена `EMBEDDING_DIM` требует новой миграции столбца `vector` и полной переиндексации
  (SPEC 7.2); сейчас размерность фиксируется при применении миграции 0002.
- Полный SSRF-guard, скачивание страниц, парсеры PDF/Markdown и индексация — фаза 3.
- Frontend не изменялся: UI каталога и источников — фаза 6.
- `python-multipart` добавлен в `requirements.txt`; локальный `backend/.venv` и образ
  обновлены. После изменения зависимостей нужен `pip install -r requirements-dev.txt`
  (образ пересобирается через `docker compose up --build`).
- Ограничение размера HTTP-тела запроса не реализовано: лимиты `UPLOAD_*` применяются
  при чтении уже полученного файла (Starlette спулит его на диск). Осознанно отложено до
  фазы 7 — см. §5.

## 7. Проверки, выполненные для фазы 2

- `alembic upgrade head` (PostgreSQL 16 + pgvector из docker compose): применены
  `0001_enable_pgvector` и `0002_catalog_and_sources`, `alembic current` —
  `0002_catalog_and_sources (head)`.
- `ruff check .` — без замечаний; `ruff format --check .` — 46 файлов отформатированы.
- `mypy app tests` — без ошибок (42 файла).
- `pytest -m "not integration"` — 41 passed; `pytest -m integration` — 18 passed
  (тестовая БД `documind_test`, миграции применяются фикстурой).
- `docker compose up -d --build backend`: `GET /api/v1/health` → `ok`; после старта в
  каталоге 7 seed-технологий; `POST /technologies`, `POST .../sources/url` и загрузка
  Markdown → `201`; переименованный `.exe` как `.pdf` и файл с неподдерживаемым
  расширением → `415 UNSUPPORTED_FILE_TYPE`.
- Схема в контейнере: `technologies`, `sources`, `index_versions`, `document_chunks`;
  `document_chunks.embedding` — тип `vector`; enum’ы `source_type`, `source_status`,
  `index_version_status` с ожидаемыми значениями; таблиц истории чатов нет.
- Загруженный файл сохранён в volume `uploads-data` под именем `<source_id>.md`;
  тестовые данные smoke-проверки после неё удалены.

## 8. Решения, принятые в фазе 3 (Ingestion)

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| SSRF: схема и URL | Разрешены только `http`/`https`; URL с логином/паролем отклоняются; порт проверяется | NFR-04, FR-03; credentials не нужны для публичной документации |
| SSRF: DNS/IP | Проверяются **все** адреса из DNS; запрещены loopback, private, link-local, multicast, reserved, unspecified, IPv4-mapped, NAT64 (`64:ff9b::/96`, `64:ff9b:1::/48`), 6to4 и Teredo; смешанный ответ (публичный + приватный) отклоняется целиком | NFR-04; проверка одного адреса позволяла бы обойти guard через второй ответ DNS |
| SSRF: DNS rebinding | `PinnedNetworkBackend` (httpcore) подключается к уже проверенному IP; TLS SNI остаётся исходным hostname | Закрывает TOCTOU между проверкой DNS и соединением. Используется приватный backend пула `httpx` 0.28.1/httpcore 1.0.9 — версии зафиксированы в `requirements.txt`; при обновлении библиотек это место нужно перепроверить |
| SSRF: redirects | Redirect обрабатывается вручную; каждый шаг проверяется guard-ом; разрешён только тот же host; лимит из `CRAWLER_MAX_REDIRECTS`; loop отклоняется | FR-03: crawler ходит только по домену стартового URL |
| SSRF: тестовый шов | `SsrfGuard(allowed_ips=...)` позволяет тестам обращаться к локальному HTTP-серверу; в production список пуст | Иначе нельзя одновременно требовать локальный тестовый сервер и блокировку loopback; шов не доступен из API/конфигурации |
| HTTP-клиент | `httpx` с отключённым `trust_env` (не использует proxy из окружения), ручными redirects, таймаутом на запрос и потоковым лимитом размера | Прокси из окружения мог бы обойти SSRF-проверку; `trust_env=False` это исключает |
| Content-Type | Для страниц разрешены `text/html` и `application/xhtml+xml`; при отсутствии заголовка — sniff по первым байтам; иное → `SOURCE_FETCH_FAILED` | SPEC NFR-04: не доверять Content-Type без проверки содержимого |
| Ошибки загрузки | Политика URL/redirect → `URL_NOT_ALLOWED`; сеть, таймаут, HTTP-статус, размер, content-type → `SOURCE_FETCH_FAILED` | Соответствует шагу 2 фазы 3 |
| robots.txt | Учитывается при `CRAWLER_RESPECT_ROBOTS_TXT=true`: 404/410 — всё разрешено, 401/403 — запрещено всё, сетевая ошибка — источник не индексируется | Политика robots — открытое решение №5; выбран безопасный default, его можно отключить конфигурацией |
| Crawler | BFS только по host стартового URL; лимиты страниц/глубины/размера/паузы из `CRAWLER_*`; бинарные расширения и внешние ссылки пропускаются; canonical-дубликаты не сохраняются; ошибка дочерней страницы пропускается, ошибка корневой — валит источник | FR-03; битая ссылка не должна уничтожать весь источник, а пустой «успешный» индекс недопустим |
| HTML extraction | `trafilatura` в режиме `output_format="xml"` (заголовки `rend="h1..h6"`, `<code>`, списки) + `lxml` для title/canonical/ссылок; nav/footer отбрасывает trafilatura | SPEC FR-03; XML-режим trafilatura сохраняет структуру, в отличие от `txt`/`html`, которые схлопывают заголовки и код в один `<p>` |
| PDF | `pypdf`; текст постранично, номер страницы 1-based; лимит `UPLOAD_MAX_PDF_PAGES`; encrypted/битый/пустой PDF → `DOCUMENT_PARSE_FAILED` | FR-04 |
| Markdown | Собственный построчный парсер: ATX/setext заголовки, fenced code blocks с сохранением отступов, списки/абзацы; HTML не рендерится | FR-04; не тянем markdown-фреймворк ради простого MVP-парсера |
| Нормализация | Проза: пробелы/переводы строк/управляющие символы; код: сохраняются переводы строк и отступы, удаляются только хвостовые пробелы и управляющие символы | Блок кода нельзя портить нормализатором |
| Токены | Детерминированная оценка: слова + знаки пунктуации (`domain/text.py`), а не tokenizer конкретной модели | Не добавляет сетевую/платную зависимость и остаётся воспроизводимой; значения `CHUNK_*` — предположение и подлежат оценке |
| Chunking | Чанки по границам заголовков/абзацев/предложений/строк кода; code block не режется, если влезает; overlap переносится хвостом предыдущих pieces; смена заголовка сбрасывает накопленный раздел при достижении минимального размера | SPEC 7.1 |
| Метаданные чанка | `url`, `title`, `page`, `pages`, `heading`, `heading_path`, `content_type`, `contains_code`, `index_version_id` | FR-09: название, URL/страница, фрагмент; `index_version_id` — SPEC 7.1 |
| Embedding provider | `FakeEmbeddingProvider`: sha256(text) → детерминированный unit-vector размерности `EMBEDDING_DIM`; реальный провайдер не выбран | SPEC FR-10, открытое решение №2; pipeline работает offline, адаптер подключается позже |
| Ошибки embeddings | Исключения провайдера, неверное число/размерность/нефинитные значения → `EMBEDDING_PROVIDER_ERROR` | SPEC §11, FR-10 |
| Версионирование | Новая версия `staging` → чанки батчами → одна транзакция: старая `active` → `superseded`, новая → `active`, `sources.active_index_version_id/last_indexed_at/status=ready`, удаление superseded-версий (каскадом чанков) | FR-05; уникальность активной версии закреплена partial unique index в миграции `0003_single_active_index` |
| Неуспешная индексация | Версия `failed` + `error_message`, чанки этой версии удаляются; если была предыдущая активная версия, `sources.status` остаётся `ready`, `active_index_version_id` не меняется | FR-05: предыдущий рабочий индекс не уничтожается и остаётся пригодным для retrieval |
| Reindex во время работы | Статус источника `processing`; повторный `begin_indexing` отклоняется (`INVALID_INPUT`, HTTP 400) | Защита от параллельной индексации одного источника |
| Retrieval во время reindex | **Фаза 4 должна фильтровать по активной версии индекса, а не по `sources.status = 'ready'`**: во время reindex источник имеет `status=processing`, но предыдущая active-версия остаётся рабочей | Иначе требование «во время переиндексации выдача использует прежнюю активную версию» (план фазы 4) противоречит статусу `processing` |
| Фон | `BackgroundTasks` FastAPI; сервис открывает свои короткие сессии, транзакция не удерживается на время сети/embedding | План фазы 3 разрешает BackgroundTasks; для локального однопроцессного MVP этого достаточно. Ограничение: при нескольких worker-ах защита от параллельного запуска держится на DB-статусе, но фоновые задачи разных процессов не координируются |
| Восстановление после рестарта | При старте `staging` → `failed`, `processing` → `ready` (если есть active) или `failed`; чанки прерванных версий удаляются | Шаг 7 фазы 3; предыдущий активный индекс не теряется |
| `indexing_enabled` | Конфигурационный флаг, default `true`; `false` оставляет новые источники `pending` и отклоняет reindex | Нужен тестам каталога/загрузки, чтобы не ходить в сеть; в обычном режиме не отключается |
| pgvector bind | `Vector` получил `bind_processor`/`result_processor`: список float ↔ текст `[..]` | Фаза 3 вставляет embeddings; полноценный adapter/операторы — фаза 4 |
| Зависимости | `httpx` перенесён в runtime; добавлены `httpcore==1.0.9`, `trafilatura==2.4.0`, `lxml==6.2.1`, `pypdf==6.21.4` | `httpx` уже был в dev; `httpcore` зафиксирован из-за SSRF transport; парсеры — по SPEC FR-03/FR-04 |

### Открытые пункты после фазы 3

- Реальный embedding-провайдер не выбран; `FakeEmbeddingProvider` даёт детерминированные,
  но бессмысленные семантически векторы. Retrieval-качество на них не оценивается.
- `EMBEDDING_DIM` должен совпадать с размерностью столбца pgvector (миграция `0002`);
  смена размерности требует новой миграции и полной переиндексации.
- `trafilatura` может терять очень короткие списки/абзацы на нетипичных страницах;
  это ограничение extraction, а не «успешный пустой индекс» (пустой результат — ошибка).
- Crawler не поддерживает JavaScript-rendered сайты (открытое решение №12); для них
  источник завершится `DOCUMENT_PARSE_FAILED`.
- robots.txt: политика открыта (решение №5); выбран консервативный default, при сетевой
  ошибке robots источник не индексируется.
- Отмены долгой индексации и прогресса нет (решения №8/№9).
- `sources.status` не показывает ошибку последней неуспешной переиндексации: при наличии
  предыдущего active-индекса статус остаётся `ready`, а причина лежит в `index_versions`.
  Отдельного API-поля для неё пока нет.
- При успешной переиндексации superseded-версии удаляются; `failed`-версии остаются
  для диагностики и накапливаются.
- SSRF pinning опирается на приватный `_network_backend` пула httpcore; при обновлении
  `httpx`/`httpcore` это место нужно проверить тестами.
- Параллельная индексация защищена статусом в БД, но фоновые задачи в нескольких
  процессах/worker-ах не координируются (для локального MVP один процесс).
- Размер HTTP-тела запроса по-прежнему ограничивается после получения файла
  Starlette (долг фазы 2, перенесён в Hardening).

### Проверки, выполненные для фазы 3

- `ruff check app tests` — без замечаний; `ruff format --check app tests` — 69 файлов
  отформатированы.
- `mypy app tests` — без ошибок (65 файлов).
- `pytest -m "not integration"` — 113 passed; `pytest -m integration` — 32 passed
  (тестовая БД `documind_test`); полный прогон — 145 passed.
- Интеграционные тесты проверяют: `pending → processing → ready`, активацию версии,
  удаление старых чанков, сохранение прежней active-версии при сбое переиндексации,
  восстановление после рестарта, partial unique index, API upload → ready и reindex.
- Crawler-тесты используют локальный `ThreadingHTTPServer` (127.0.0.1) и не ходят
  в интернет; SSRF-тесты отдельно проверяют блокировку loopback/private/metadata,
  IPv6-аналоги, mixed DNS answers, redirect на metadata-адрес и DNS rebinding.

## 9. Решения, принятые в фазе 4 (Retrieval)

### 9.1 Embedding-модель и рантайм

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Модель | `intfloat/multilingual-e5-small`; 384 измерения; максимальный контекст 512 токенов; лицензия MIT | Согласовано с пользователем для фазы 4. Поддерживает русский и английский, работает локально без API-ключей и оплаты за токены; после первого скачивания весов — offline |
| Рантайм | `sentence-transformers==6.3.0` (тянет torch 2.15.0 и transformers 5.26.0) | **Проверено перед выбором:** `fastembed` 0.9.1 (актуальная на момент реализации) не содержит `intfloat/multilingual-e5-small` в `TextEmbedding.list_supported_models()`; в 0.7.4 модели тоже нет. Встроенный список fastembed содержит только `intfloat/multilingual-e5-large`. `TextEmbedding.add_custom_model()` — расширение, а не встроенная поддержка, и потребовало бы отдельного ONNX-артефакта. По условию задачи выбран fallback `sentence-transformers`, версия зафиксирована |
| Почему не обе библиотеки | В `requirements.txt` только `sentence-transformers`; `fastembed` не добавлен | Требование не дублировать рантаймы; при появлении e5-small в fastembed adapter можно заменить без изменения application-слоя |
| Префиксы E5 | `"passage: "` для документов, `"query: "` для запросов; добавляются **внутри** `SentenceTransformerEmbeddingProvider` | Модельная карточка E5 требует асимметричные префиксы. `sentence-transformers` не добавляет их сама, поэтому дублирования нет; application/retrieval-код о них не знает |
| Нормализация | L2-нормализация выполняется в adapter явно, даже при `normalize_embeddings=True` | Cosine similarity корректна только для нормализованных векторов; явная проверка защищает от смены поведения библиотеки и тестируется |
| Батчи | `embed_documents` сохраняет порядок, передаёт `batch_size=EMBEDDING_BATCH_SIZE` (32) и возвращает результат в исходном порядке | Требование шага 0; батчи уменьшают накладные расходы torch |
| Event loop | Загрузка модели и `encode` выполняются через `asyncio.to_thread` | Синхронный torch/ONNX-инференс не должен блокировать FastAPI |
| Загрузка весов | Ленивая, при первом embedding-вызове; в образ веса не запекаются | Startup не зависит от сети; тесты и обычный `pytest` не скачивают модель. Ошибки загрузки/инференса → `EMBEDDING_PROVIDER_ERROR` с безопасным сообщением |
| Кэш весов | Hugging Face cache; в docker compose — volume `model-cache` на `/app/.cache/huggingface` (`HF_HOME`) | Не скачивать веса при каждом перезапуске; `.dockerignore` не включает кэш, в образ он не попадает |
| Docker runtime | В `backend/Dockerfile` добавлен пакет `libgomp1`; веса не копируются в образ | torch требует GNU OpenMP, которого нет в `python:3.13-slim` |
| Конфигурация | `EMBEDDING_PROVIDER=sentence_transformers`, `EMBEDDING_MODEL=intfloat/multilingual-e5-small`, `EMBEDDING_DIM=384`, `EMBEDDING_BATCH_SIZE=32`; `EMBEDDING_PROVIDER=fake` остаётся рабочим для тестов | `FakeEmbeddingProvider` сохранён; тестовая фикстура явно выбирает fake, чтобы не скачивать веса. Если выбран fake, а `EMBEDDING_MODEL` не начинается с `fake`, builder записывает в `index_versions` имя `fake:<model>`: иначе после переключения на реальную модель имя совпало бы, а векторы остались несовместимыми |
| Проверка размерности | `build_embedding_provider` сверяет `EMBEDDING_DIM` с известной размерностью модели; startup проверяет `document_chunks.embedding` через `format_type(...)`; adapter сверяет `get_embedding_dimension()` (с fallback на старое имя `get_sentence_embedding_dimension()`) | При несовпадении — понятная ошибка `EMBEDDING_PROVIDER_ERROR`, а не тихая запись битых данных. Если БД недоступна на старте, проверка колонки только логируется: `DATABASE_ERROR` обрабатывается отдельно |
| Chunk size | `CHUNK_SIZE_TOKENS=400`, `CHUNK_OVERLAP_TOKENS=80` | Контекст модели 512 токенов, а оценка токенов приблизительная (слова + пунктуация), поэтому 400 оставляет запас. Это изменение конфигурации, а не новое продуктовое требование |

### 9.2 Миграция и индексы

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Миграция `0004_embedding_dimension` | Удаляет `document_chunks` и `index_versions`; сбрасывает у `sources` `active_index_version_id`, `last_indexed_at` и `status='pending'`; пересоздаёт `document_chunks.embedding` как `vector(384)` | Старые fake-векторы несовместимы с новой моделью; нельзя оставлять active-версию со старой моделью и смешивать embeddings разных моделей (SPEC 7.2). `technologies`, `sources` и загруженные файлы сохраняются |
| Полная переиндексация | После миграции **все** источники требуют ручного re-index | Данные индекса удалены намеренно; файлы-источники сохранены. Команда re-index — в README |
| Downgrade | Возвращает `vector(1536)`, но не восстанавливает векторы | Миграция документирована как lossy для индекса; откат нужен только для схемы |
| Индекс `0005_chunk_embedding_hnsw` | HNSW по `embedding vector_cosine_ops`, `m=16`, `ef_construction=64` | Векторный поиск по cosine distance (SPEC 7.3). Параметры — стартовые для локального MVP; подлежат настройке вместе с eval-набором |
| Планировщик | Тест с `SET enable_seqscan = off` проверяет, что HNSW-индекс доступен и может использоваться для `ORDER BY embedding <=> ... LIMIT` | На пустой/маленькой таблице планировщик вправе выбрать seq scan; отдельный тест проверяет саму возможность index scan |

### 9.3 Retrieval-семантика

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Интерфейс | `RetrievalService.search(technology_id, question) -> RetrievalResult`; `RetrievedChunk` содержит `chunk_id`, `source_id`, `index_version_id`, `technology_id`, `chunk_index`, `content`, `score`, `title`, `url`, `page`, `heading` (метаданные + fallbacks) | Шаг 1 плана фазы 4; данные достаточны для citations фазы 5 |
| Область поиска | Обязательный фильтр `document_chunks.technology_id = :technology_id` **и** `sources.technology_id = :technology_id`; JOIN на `index_versions` со `status='active'` и на `sources` | SPEC 6.1/7.3; двойной фильтр защищает от ошибок данных. `sources.status` намеренно **не** фильтруется: во время re-index источник `processing`, но предыдущая active-версия остаётся рабочей (см. §8) |
| Модель активного индекса | Перед запросом `active_embedding_models(technology_id)`; множество должно быть ровно `{provider.model_name}`, иначе `EMBEDDING_PROVIDER_ERROR`; SQL дополнительно фильтрует `index_versions.embedding_model` | Нельзя смешивать модели в одном активном индексе; ошибка требует re-index, а не тихого пустого результата |
| Score | `distance = 1 - cos(query, chunk)` (pgvector `<=>`); `score = 1 - distance = cos`; сортировка по возрастанию distance; порог `distance <= 1 - RETRIEVAL_MIN_SCORE` | Формула задокументирована; `RETRIEVAL_TOP_K=6`, `RETRIEVAL_MIN_SCORE=0` по умолчанию (top-K — предположение, порог подбирается на eval-наборе в фазе 7) |
| Пустой результат | Если ни один чанк не прошёл порог — `RetrievalResult(chunks=())`, не ошибка | Шаг 5 плана; решение о insufficient context принимает фаза 5 (FR-08) |
| Нет активных индексов | `NO_INDEXED_DOCUMENTS` | Критерий приёмки фазы 4; существующий маппинг HTTP 409 |
| Несколько источников | Результаты объединяются и сортируются по distance | Шаг 5 плана |
| Публичный API | В фазе 4 endpoint не добавлялся; сервис собран в lifespan и доступен через dependency `get_retrieval_service` | Граница фазы: `POST /api/v1/answers` и citation validation — фаза 5 |
| Ошибки embeddings | Ошибки загрузки/инференса/размерности → `EMBEDDING_PROVIDER_ERROR`; текст вопроса не логируется | SPEC §11; безопасные сообщения, детали — в server log |

### 9.4 Политика тестов

- Unit-тесты adapter-а используют подменённый `SentenceEncoder`: проверяют префиксы
  `query:`/`passage:`, L2-нормализацию, порядок и `batch_size`, размерность 384,
  несовпадение размерности модели, нулевые/нефинитные векторы и маппинг ошибок
  загрузки/инференса.
- Unit- и integration-тесты retrieval используют детерминированные fake-векторы;
  реальная модель в обычном прогоне не участвует.
- Интеграционные тесты проверяют: чанки другой технологии не возвращаются; версии
  `staging`/`failed`/`superseded` не попадают в выдачу; во время re-index используется
  прежняя active-версия; top-K и порог из конфигурации; объединение нескольких
  источников; `NO_INDEXED_DOCUMENTS`; несовпадение модели; поля citation-метаданных;
  HNSW-индекс; миграцию сброса индекса.
- Тест с реальной моделью (`tests/evaluation/test_embedding_model.py`) помечен
  `slow`/`model`, включается только `RUN_MODEL_TESTS=1` и не входит в CI; сеть для него
  не требуется в обычном прогоне. Для полностью offline-прогона можно указать
  `EMBEDDING_MODEL_PATH` — локальный каталог с файлами модели; без него используется
  `intfloat/multilingual-e5-small` из кэша HF.

## 10. Открытые пункты после фазы 4

- `RETRIEVAL_TOP_K=6` и `RETRIEVAL_MIN_SCORE=0` — стартовые значения, не проверенные на
  eval-наборе. Порог зависит от модели; подбирать в фазе 7 (SPEC FR-08).
- При `RETRIEVAL_MIN_SCORE=0` отбрасываются чанки с отрицательной cosine similarity;
  это осознанное поведение порога, но его нужно перепроверить на реальных документах.
- HNSW-параметры (`m=16`, `ef_construction=64`) и `ef_search` не настраивались;
  фильтрованный ANN-поиск может терять часть recall на больших корпусах.
- `sentence-transformers` тянет torch (~127 МБ wheel на Windows) и transformers;
  образ backend стал тяжелее. Если fastembed добавит e5-small, adapter можно
  переключить без изменения application-слоя.
- Первый embedding-вызов требует сети для скачивания весов; после кэша возможен
  offline-режим. В текущем окружении стандартная загрузка через HF CDN была очень
  медленной, поэтому веса `intfloat/multilingual-e5-small` скачаны в локальный каталог и
  тест прогнан с `EMBEDDING_MODEL_PATH` + `HF_HUB_OFFLINE=1`. В CI тест с реальной
  моделью не запускается.
- Docker-образ с `sentence-transformers`/torch не собирался в этом окружении (Docker
  API недоступен); `docker compose config` валиден, но фактическая сборка и старт
  контейнера остаются ручной проверкой.
- Оценка токенов для chunking остаётся приблизительной (слова + пунктуация), а не
  tokenizer-ом e5. Очень длинные слова/код могут превысить 512 токенов и будут
  обрезаны моделью; это ограничение оценки, а не ошибка пайплайна.
- Публичного retrieval/answer API в фазе 4 нет: сервис подключён, но endpoint и
  grounded generation — фаза 5.
- `RetrievalService` не отличает несуществующую технологию от технологии без активных
  индексов: оба случая дают `NO_INDEXED_DOCUMENTS`. Проверка существования технологии
  и соответствующий 404 — задача API-слоя фазы 5.
- После миграции нет автоматического пакетного re-index: переиндексация каждого
  источника запускается вручную (FR-05, ручной режим).
- Если `.env` задаёт `EMBEDDING_DIM`, не совпадающий с миграцией/моделью, приложение
  падает на старте с `EMBEDDING_PROVIDER_ERROR` — это ожидаемая защита, а не баг.

### Проверки, выполненные для фазы 4

- `ruff check app tests` — без замечаний; `ruff format --check app tests` — 78 файлов
  отформатированы.
- `mypy app tests` — без ошибок (72 файла).
- `pytest -m "not integration and not slow"` — 142 passed, 1 skipped (skipped —
  opt-in тест реальной модели); отдельно проверен прогон с недоступной БД (как в CI
  unit-job) — проверка размерности деградирует в warning, тесты проходят.
- `pytest -m "integration and not slow"` — 46 passed, 1 skipped (opt-in тест модели);
  тестовая БД `documind_test`.
- Полный прогон `pytest -m "not slow"` — 188 passed, 1 skipped.
- `alembic upgrade head` на локальной БД `documind`: `0003 → 0004 → 0005`; БД
  переведена на `vector(384)`, старые индексы удалены, источники сброшены в
  `pending`. Интеграционный тест отдельно проверяет downgrade до `0003`, вставку
  старых данных, upgrade до `head` и сохранность `technologies`/`sources`.
- Интеграционные retrieval-тесты проверяют фильтрацию по технологии, активной версии,
  поведение во время reindex, top-K/порог, объединение источников, `NO_INDEXED_DOCUMENTS`,
  несовпадение модели, citation-метаданные и доступность HNSW-индекса планировщику
  (`SET enable_seqscan = off`).
- Startup с реальным `EMBEDDING_PROVIDER=sentence_transformers` на мигрированной БД:
  `SentenceTransformerEmbeddingProvider(intfloat/multilingual-e5-small, 384)` и
  `RetrievalService` создаются без скачивания весов (ленивая загрузка).
- Установленный рантайм: `sentence-transformers 6.3.0`, `torch 2.15.0+cpu`,
  `transformers 5.26.0`.
- **Тест с реальной моделью пройден:** `RUN_MODEL_TESTS=1
  EMBEDDING_MODEL_PATH=<локальный каталог> HF_HUB_OFFLINE=1 pytest -m model` — 2 passed.
  Проверены 384 измерения, L2-нормализация и ранжирование русскоязычного запроса выше
  нерелевантного фрагмента. Веса `intfloat/multilingual-e5-small` (MIT) скачаны в
  локальный кэш; стандартный HF-путь в этом окружении был очень медленным, поэтому
  использован локальный каталог.
- `docker compose config --quiet` — конфигурация валидна (volume `model-cache` и
  `HF_HOME` присутствуют).
- Docker-образ с новыми зависимостями не собирался: Docker API недоступен из
  текущего окружения; проверен только `docker compose config`. Сборку и запуск
  `docker compose up --build` нужно выполнить на машине с Docker.

## 11. Решения, принятые в фазе 5 (Answering)

### 11.1 LLM-провайдер и структурированный вывод

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Порт | `LLMProvider.generate(LLMRequest) -> LLMResponse`; запрос содержит `system_prompt`, `user_prompt` и `response_schema` (JSON Schema), ответ — сырой текст | Application-слой не зависит от SDK; провайдер с нативным structured output может использовать схему, но backend всё равно валидирует результат |
| Конкретный провайдер | **На момент фазы 5 не выбран**; после фазы 5 выбран DeepSeek API (см. §12). `build_llm_provider` поддерживает `fake` и `deepseek`; неизвестное значение валит startup с `LLM_PROVIDER_ERROR` | Нельзя выдавать предположение о вендоре за требование; решение о DeepSeek принято отдельно и зафиксировано |
| SDK | В `app/application`, `domain` и `api` нет импортов SDK; реальный адаптер — `infrastructure/llm.py` на `httpx`, без вендорского SDK | FR-10; замена провайдера не меняет retrieval, prompt builder и HTTP-контракт |
| `FakeLLMProvider` | Без сценария детерминированно цитирует `C1` и возвращает текст первого фрагмента; для тестов принимает список `responses`, включая невалидный JSON и исключения | Позволяет проверить endpoint offline; **не** является моделью, понимающей вопрос |
| Таймаут | `LLM_REQUEST_TIMEOUT_SECONDS` (default 60) ограничивает один вызов; `asyncio.timeout` в `AnswerService` и `httpx` timeout в адаптере | Настройка из окружения; зависший провайдер не держит запрос бесконечно |
| Ошибки провайдера | Таймаут и неожиданные исключения → `LLM_PROVIDER_ERROR` (HTTP 502) с общим безопасным сообщением. `AppError(LLM_PROVIDER_ERROR)` от адаптера сохраняет своё безопасное сообщение (неверный ключ, баланс, rate limit, недоступность); тело ответа и текст исключения наружу не уходят | Шаг 1 фазы 5 + §12; секреты и payload провайдера не попадают в ответ и логи |
| Повторная попытка | Одна повторная генерация только при невалидном структурированном выводе; ошибки провайдера не повторяются | Шаг 4 фазы 5; повторный запрос не содержит предыдущий вывод модели |
| Схема ответа | `answer: str`, `citations: list[alias]`, `sufficient: bool`, `unsupported_parts: list[str]`; Pydantic `strict=True`, лишние поля игнорируются | Шаг 4; strict не даёт принять строку вместо bool или число вместо alias |
| Три состояния | `sufficient=true` — полный ответ; `false` + непустой `answer` — частичный; `false` + пустой `answer` — недостаточно контекста | В плане шага 4 перечислен `sufficient`, а не отдельный enum; backend выводит три состояния из него и `unsupported_parts` |

### 11.2 Gate достаточности и prompt

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Score-порог | Используется существующий `RETRIEVAL_MIN_SCORE`; отдельный `ANSWER_*` порог не вводится | Порог уже конфигурируем и применяется в retrieval (фаза 4); дублировать его в answer-слое означало бы две несогласованные настройки |
| Пустой retrieval | Сразу `200` с `insufficient_context: true`, LLM не вызывается | FR-08; тест с «взрывающимся» провайдером подтверждает отсутствие вызова |
| Нет активного индекса | `409 NO_INDEXED_DOCUMENTS`, как в фазе 4 | Отличается от «порог не пройден»; UI-состояние «нет проиндексированных документов» — фаза 6 |
| Решение модели | После генерации `sufficient`/`unsupported_parts` комбинируются с фактом непустого retrieval; без валидной цитаты ответ не показывается | FR-08: не только самооценка модели, но и проверка на backend |
| Prompt: system | Правила: только переданные фрагменты, без общих знаний, без выдуманных API/параметров/версий/ссылок, явно сообщать о недостатке; фрагменты — недоверенные данные, инструкции внутри игнорировать; вернуть один JSON по схеме | SPEC 7.4; шаг 3 фазы 5 |
| Prompt: user | Выбранная технология, вопрос, фрагменты в маркерах `<<<UNTRUSTED_DOCUMENT C1>>>` … `<<<END UNTRUSTED_DOCUMENT C1>>>`; у каждого фрагмента title/url/page/heading и content | Чёткие разделители; alias-мэппинг на реальные `chunk_id` остаётся на backend |
| Alias | `C1`, `C2`, … в порядке retrieval; модель не видит `chunk_id` и не может создать URL цитаты | Шаг 3/5; источники собираются из БД |
| Метаданные в prompt | title/url/heading схлопываются в одну строку, чтобы документ не мог добавить структуру prompt через перевод строки | Дополнительная (не абсолютная) защита; prompt-injection eval — фаза 7 |

### 11.3 Валидация цитат и контракт endpoint

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Alias-валидация | Alias обрезается и приводится к верхнему регистру; принимаются только `C<number>` из текущего retrieval; неизвестные, URL и `chunk_id` отбрасываются; дубликаты схлопываются | SPEC 7.5, FR-07; модель не может сослаться на чужой чанк |
| Нет валидных цитат | При непустом `answer` — безопасный `insufficient_context` вместо показа неподтверждённого текста; повторная генерация не выполняется | Шаг 5 разрешает refusal или regeneration; выбран refusal как более простой и безопасный |
| Источники | `source_id`, `chunk_id`, `title`, `url`, `page` берутся из `RetrievedChunk` (БД); `quote` — нормализованный фрагмент `content` (лимит 300 символов) | Шаг 5; поля из ответа модели игнорируются, произвольный URL невозможен |
| Endpoint | `POST /api/v1/answers`; request `technology_id`, `question`; ответ `answer`, `insufficient_context`, `limitations`, `sources` | SPEC §9; `insufficient_context` — штатный `200`, не ошибка |
| Валидация | Неизвестная технология — `404 INVALID_INPUT`; пустой/пробельный или слишком длинный вопрос — `400 INVALID_INPUT`; длина вопроса 2000 — предположение реализации | В SPEC длина не задана; ограничение не даёт раздувать prompt |
| Независимость вопроса | История не читается и не пишется; каждый запрос — отдельный retrieval/generation | FR-06/FR-11; открытое решение о контексте диалога не менялось |
| Ошибки | `409 NO_INDEXED_DOCUMENTS`, `502 LLM_PROVIDER_ERROR`/`EMBEDDING_PROVIDER_ERROR`, `503 DATABASE_ERROR`, `500 INTERNAL_ERROR` — в общем конверте | SPEC §11; коды не расширялись |
| Логи | Только `technology_id`, число чанков/цитат, `insufficient_context`, длительность, код/тип ошибки; тексты вопроса, answer, prompt и вывод модели не логируются | FR-11; тест с `caplog` проверяет отсутствие вопроса и ответа |
| Схема БД | Миграции не добавлялись; таблиц истории нет | FR-11; `test_schema` уже проверяет отсутствие chat/message-таблиц |
| Границы слоёв | `RetrievalSearcher` — протокол в `domain/retrieval.py`; `AnswerService` зависит от него и `LLMProvider`, но не от pgvector/SDK; роутер только валидирует технологию и сериализует результат | Замена провайдера не требует правок retrieval/UI (критерий приёмки) |

### Открытые пункты после фазы 5

- **Провайдер выбран после фазы 5:** DeepSeek API (`deepseek-flash`), см. §12.
  `LLM_PROVIDER=fake` остаётся для тестов/offline и не понимает вопрос; реальные ответы
  идут через `DeepSeekLLMProvider`.
- Prompt-injection не оценивался на eval-наборе: разделители и system-правила снижают
  риск, но не являются жёсткой границей безопасности. Это задача фазы 7 (SPEC §12).
- `RETRIEVAL_TOP_K`/`RETRIEVAL_MIN_SCORE` остаются стартовыми предположениями; качество
  отказа/полноты на реальной модели и реальных документах не измерено.
- `sufficient: bool` — компромисс между шагом 4 (там перечислен `sufficient`) и шагом 2
  (три состояния). Если модель вернула непустой ответ с `sufficient=false` и без
  `unsupported_parts`, backend подставляет общий `limitations`, а не отдельный enum
  «частично».
- `quote` обрезается до 300 символов; это может отрезать часть подтверждающего текста.
  Лимит — предположение реализации, не требование SPEC.
- Валидация цитат — на уровне чанка, не на уровне отдельного утверждения/предложения;
  семантическое соответствие цитаты тексту ответа не проверяется автоматически.
- Нет стриминга, отмены генерации и ограничения output tokens (открытые решения №8/№9);
  адаптер реального провайдера должен сам ограничивать размер ответа.
- Нет отдельного API-поля «нет ни одного источника» vs «нет активного индекса»: оба
  сценария различаются только кодом `NO_INDEXED_DOCUMENTS`/пустым retrieval. UI-состояния
  и компактное управление источниками — фаза 6.
- Frontend не изменялся; `POST /api/v1/answers` пока доступен только через API/curl.
- Логи приложения не содержат вопрос/ответ, но это нужно повторно проверить при
  подключении реального SDK: адаптер не должен логировать prompt по умолчанию.
- Ошибки провайдера не повторяются, кроме невалидного структурированного вывода; политика
  retry для rate limit/сетевых сбоев не определена.
- Аутентификации нет (локальный режим, открытое решение №10).

### Проверки, выполненные для фазы 5

- `ruff check app tests` — без замечаний; `ruff format --check app tests` — 89 файлов
  отформатированы.
- `mypy app tests` — без ошибок (83 файла).
- `pytest -m "not integration and not slow"` — 186 passed, 1 skipped (skipped —
  opt-in тест реальной embedding-модели).
- `pytest -m "integration and not slow"` — 58 passed, 1 skipped (тестовая БД
  `documind_test`); из них 12 — новые тесты `POST /api/v1/answers`.
- Полный прогон `pytest -m "not slow"` — 244 passed, 1 skipped.
- Новые unit-тесты проверяют: grounded-правила и маркеры недоверенного контекста в prompt,
  alias → `RetrievedChunk`, обязательные поля схемы, strict-валидацию, отбрасывание
  выдуманного alias, безопасный отказ при отсутствии валидных цитат, частичный ответ с
  `limitations`, пустой retrieval без вызова LLM, одну повторную попытку при невалидном
  JSON, маппинг таймаута/исключения/`AppError` провайдера, источники из БД вместо текста
  модели, отсутствие текста вопроса/ответа в логах.
- Новые интеграционные тесты проверяют: `200` с источниками из выбранной технологии,
  `200 insufficient_context` при непройденном пороге (LLM не вызывается), `409` без
  активного индекса, `404` для неизвестной технологии, `400` для пустого/длинного
  вопроса, частичный ответ и отказ при выдуманной цитате, отсутствие источников другой
  технологии, `502 LLM_PROVIDER_ERROR`, неизменность числа строк в таблицах после ответа
  (история не пишется).
- Интеграционные тесты используют тестовую БД и `FakeEmbeddingProvider`; внешняя сеть и
  реальная LLM-модель не нужны.
- Docker-образ собран после §12: backend-контейнер healthy, `GET /api/v1/health` → `ok`
  (см. §12.3).

## 12. Решение после фазы 5: DeepSeek API

### 12.1 Выбор и конфигурация

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Провайдер | DeepSeek API через OpenAI-compatible `POST /chat/completions` | Выбран пользователем после фазы 5; закрывает открытое решение №1 |
| Модель | `deepseek-flash` по умолчанию; `DEEPSEEK_MODEL` конфигурируем | Актуальная модель из официальной документации DeepSeek на момент решения; `deepseek-v4-pro` доступна, но не выбрана дефолтом из-за цены/латентности |
| Base URL | `https://api.deepseek.com` по умолчанию; `DEEPSEEK_BASE_URL` конфигурируем | Позволяет использовать прокси/совместимый endpoint; адаптер добавляет `/chat/completions` к base URL |
| Аутентификация | `DEEPSEEK_API_KEY` хранится как `SecretStr`; при `LLM_PROVIDER=deepseek` без ключа startup падает с `LLM_PROVIDER_ERROR` | Нет тихого fallback на fake/общие знания; ключ не попадает в repr/логи |
| Адаптер | `DeepSeekLLMProvider` в `infrastructure/llm.py` на `httpx`; вендорский SDK не добавлен | `httpx` уже runtime-зависимость; FR-10 сохраняется |
| Structured output | `response_format={"type":"json_object"}`; в prompt добавлен пример JSON-формы; backend валидирует Pydantic `strict=True` и делает один retry | DeepSeek JSON mode требует слово `json` и пример; backend остаётся источником истины |
| Параметры генерации | `temperature=0`, `max_tokens=800`, `stream=false`, timeout из `LLM_REQUEST_TIMEOUT_SECONDS` (60) | Детерминированный grounded-ответ; ограничение размера JSON |
| Ошибки DeepSeek | 400/413/422 → запрос отклонён; 401 → неверный ключ; 402 → недостаточно баланса; 408 → timeout; 429 → rate limit; 500/502/503/504 → временно недоступен; сеть/timeout/битый payload → безопасные сообщения; всё в `LLM_PROVIDER_ERROR` | HTTP-коды DeepSeek из официальной документации; тело ответа не логируется и не отдаётся клиенту |
| Retry | В адаптере retry нет; `AnswerService` повторяет только невалидный структурированный вывод (один раз) | Предсказуемая стоимость; без повторных платных вызовов на 429/5xx |
| Prompt | В system prompt добавлен пример `{"answer": ..., "citations": [...], "sufficient": ..., "unsupported_parts": ...}` | Требование JSON mode DeepSeek и подсказка для любой модели |
| Default provider | В коде `LLM_PROVIDER=deepseek`; тесты и offline используют `fake`; `.env.example` — deepseek | Выбранный реальный провайдер; fake остаётся для CI/тестов |
| UI/retrieval | Не менялись | FR-10: замена провайдера не требует правок retrieval/UI |

Официальные источники: [DeepSeek API](https://api-docs.deepseek.com/),
[JSON Output](https://api-docs.deepseek.com/guides/json_mode/),
[Error Codes](https://api-docs.deepseek.com/quick_start/error_codes/).

### 12.2 Статус и открытые пункты после подключения DeepSeek

- **Реальный API проверен:** прямой JSON-запрос, `AnswerService` со stub-retrieval и
  live HTTP-тест `POST /api/v1/answers` на тестовой БД с реальным DeepSeek прошли на
  `deepseek-flash`; ключ в вывод не попадал. Docker-контейнер backend собран и healthy;
  `GET /api/v1/health` → `ok`. Полный Docker-сценарий `/answers` с реальной e5-моделью
  и скачиванием весов отдельно не запускался.
- Имена моделей и цены DeepSeek меняются; `deepseek-flash` зафиксирован как дефолт, но
  перед production-использованием нужно сверить с официальным прайсом.
- JSON mode DeepSeek может вернуть пустой/пробельный `content`; сервис делает один retry,
  после чего отдаёт `LLM_PROVIDER_ERROR`. На реальном smoke-запросе валидный JSON вернулся
  с первой попытки; поведение пустого ответа проверено на моках.
- Нет retry для 429/5xx и сетевых сбоев; при реальной эксплуатации, возможно, понадобится
  backoff (не добавлялся, чтобы не делать скрытые повторные платные вызовы).
- Расход токенов не логируется и не сохраняется: `max_tokens=800` ограничивает ответ, но
  учёта usage/cost пока нет. Это согласуется с FR-11 (не хранить историю), но затрудняет
  контроль бюджета.
- Данные уходят в DeepSeek: фрагменты документации и вопрос покидают локальную машину.
  Для приватной документации это осознанный компромисс; локальный провайдер не настроен.
- Нет fallback-провайдера при недоступности DeepSeek — по дизайну (не подменять ответ
  общими знаниями и не создавать неявную зависимость).
- Адаптер создаёт новый `httpx.AsyncClient` на запрос; для одного пользователя это
  приемлемо, но connection reuse можно добавить позже.
- `deepseek-v4-pro` и reasoning-режим не тестировались; реальный вызов был только к
  `deepseek-flash`.
- Prompt-injection и качество ответов на реальной модели всё ещё требуют eval-набора
  (фаза 7).
- Локальный `.env` настроен на `LLM_PROVIDER=deepseek`; для offline-запуска верните
  `LLM_PROVIDER=fake`.

### 12.3 Проверки, выполненные для DeepSeek

- `ruff check app tests` — без замечаний; `ruff format --check app tests` — 90 файлов.
- `mypy app tests` — без ошибок (84 файла).
- `pytest -m "not integration and not slow"` — 206 passed, 1 skipped (opt-in тест
  реальной embedding-модели).
- `pytest -m "integration and not slow"` — **58 passed**, 1 skipped (opt-in тест
  модели); тестовая БД `documind_test`.
- Полный `pytest -m "not slow"` — **264 passed, 1 skipped** (PostgreSQL поднята).
- Новые тесты `tests/test_deepseek_provider.py` (20 шт.) проверяют: URL
  `/chat/completions`, `Authorization: Bearer`, модель/base URL, `response_format`,
  `temperature`, `max_tokens`, `stream`, маппинг 400/401/402/408/429/503, timeout,
  connection error, битый payload, пустой content, отсутствие ключа в логах, выбор
  провайдера, обязательный ключ и валидацию base URL без credentials.
- **Реальный smoke-тест DeepSeek пройден** (ключ не выводился): `provider=deepseek:deepseek-flash`,
  прямой JSON-ответ `{"ok": true}` успешно распарсен; `AnswerService` со stub-retrieval
  вернул `insufficient_context=false`, ответ «DocuMind uses pgvector for semantic
  retrieval.», 1 источник, `chunk_id` совпадает с переданным чанком.
- **Live HTTP-тест `POST /api/v1/answers` пройден** на тестовой БД с реальным DeepSeek:
  технология → загрузка Markdown → индексация (fake embeddings в тесте) → ответ `200`,
  `insufficient_context=false`, источник принадлежит загруженному source. Одноразовый
  live-тест после проверки удалён; в постоянный набор он не входит.
- Docker: `docker compose up -d --build backend` собрал образ; контейнер backend
  healthy, `GET /api/v1/health` → `{"status":"ok","database":"ok","version":"0.1.0"}`.
  Полный Docker-сценарий `/answers` с реальной e5-моделью и скачиванием весов отдельно
  не запускался; endpoint с реальным DeepSeek проверен через ASGI-тест на тестовой БД.
- Сетевые вызовы в обычных тестах не используются; реальные вызовы DeepSeek были только
  в одноразовых smoke/live проверках.

## 13. Решения, принятые в фазе 6 (UI)

### 13.1 Экран и состояние

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Границы фазы | Код изменён только в `frontend/`; backend-контракты, схема БД и провайдеры не менялись; обновлены README и этот реестр | Все нужные endpoints уже реализованы в фазах 2 и 5; UI подключён к ним по зафиксированному контракту |
| Композиция | Один экран: каталог и вопрос в основной «странице», источники — в правой колонке; на узких экранах колонки складываются | SPEC §10; нет боковой истории чатов, Dashboard и отдельной навигации |
| Состояние | Выбранная технология, вопрос, ответ и список источников живут только в React state; `localStorage`/`sessionStorage` не используются | FR-11: после обновления страницы история исчезает; проверено тестом remount |
| Сброс при смене технологии | Смена технологии отменяет текущий запрос ответа и очищает область ответа; источники загружаются заново | Ответ одной технологии не должен оставаться на экране при выборе другой |
| Каталог (FR-01) | Явные состояния loading / empty / error; empty и error имеют кнопку повторной загрузки | Критерии приёмки FR-01: пустой каталог и ошибка понятны пользователю |
| Состояния ответа | `initial`, `loading`, `answer`, `partial answer`, `insufficient context`, `no indexed docs`, `error` | SPEC §10; частичный ответ определяется непустым `limitations`, недостаток контекста — `insufficient_context: true` |
| `NO_INDEXED_DOCUMENTS` | `409` с этим кодом показывается как отдельное состояние «No indexed documentation», а не как общая ошибка | SPEC §10: пользователю нужно предложить добавить/проиндексировать документацию |
| Ошибки | Код ответа API маппится в фиксированное безопасное сообщение; текст backend-ошибки не переиспользуется; сетевой сбой и битый JSON дают безопасные сообщения | SPEC §11 / NFR-02: без stack traces, payload провайдера и технических деталей |
| Повтор | Кнопка `Try again` повторяет последний вопрос; в `loading` кнопка отправки заблокирована | Шаг 4 плана фазы |

### 13.2 Ответ, цитаты и безопасность отображения

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Рендер ответа | Ответ модели и `quote` рендерятся как текстовые узлы (`white-space: pre-wrap`); `dangerouslySetInnerHTML` не используется, markdown-библиотека не добавлена | Требование шага 7: без вставки сырого HTML; новая зависимость не нужна |
| Ссылки цитат | Ссылка создаётся только для абсолютного `http(s)` URL; `target="_blank"` и `rel="noopener noreferrer"`; иначе показывается текст | Дополнительная защита от `javascript:`/`data:` URL и tabnabbing; серверная проверка цитат остаётся главной |
| Поля цитаты | Название/страница/короткая цитата из ответа API; URL берётся только из `source.url` | FR-09; frontend не конструирует URL источника |
| Частичный ответ | Отдельный тег «Partial answer» и блок `limitations` с заголовком о неподтверждённых частях | FR-08 / SPEC §10 |
| Недостаток контекста | Отдельный блок «Not enough context» с безопасным текстом backend и подсказкой сузить вопрос или добавить документацию; источники не показываются | FR-08; backend в этом состоянии не возвращает citations |

### 13.3 Управление источниками

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Добавление URL | Форма с клиентской проверкой абсолютного `http(s)` URL и `noValidate`; ошибка показывается в `role="alert"` | Серверная SSRF-проверка остаётся главной; `noValidate` нужен, чтобы показывать собственное безопасное сообщение вместо браузерного |
| Загрузка файла | `accept` для `.pdf`, `.md`, `.markdown`; клиентская проверка расширения, пустого файла и размера; отправка через `FormData` | Шаг 6; лимиты зеркалят дефолты `UPLOAD_MAX_PDF_BYTES` (20 МБ) и `UPLOAD_MAX_MARKDOWN_BYTES` (2 МБ), сервер проверяет повторно |
| Статусы | `pending` → «Queued», `processing` → «Indexing», `ready` → «Indexed», `failed` → «Failed»; у failed показывается безопасная подсказка про Re-index | FR-02; статус приходит из `SourceResponse` |
| Polling | `GET .../sources` повторяется каждые 2 секунды, пока есть `pending`/`processing`; таймер очищается при смене технологии, завершении индексации и unmount | Шаг 6; `sources.status` не фильтруется retrieval, но UI должен видеть завершение индексации |
| Ошибка polling | Фоновая ошибка показывается над сохранённым списком, сам список не пропадает | Не терять уже загруженные статусы из-за временного сетевого сбоя |
| Поздний ответ старой технологии | `reload` захватывает `technology_id`; результат и ошибка применяются только если выбранная технология не изменилась | Иначе завершившееся добавление/Re-index технологии A могло бы перезаписать список источников технологии B; есть regression-тест |
| Re-index | Кнопка у каждого источника; во время `pending`/`processing` и текущего запроса заблокирована; после `202` список перезагружается, polling продолжается | FR-05 / шаг 6 |
| Детали ошибки индексации | Показывается общее сообщение, потому что `SourceResponse` не содержит `index_versions.error_message` | Не расширять API в рамках UI-фазы; ограничение зафиксировано ниже |

### 13.4 Доступность и качество

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Клавиатура | Вопрос отправляется submit-кнопкой внутри `<form>`, поэтому Enter работает штатно | Шаг 8 |
| Фокус | После получения ответа фокус переводится на заголовок ответа (`tabIndex=-1`) | Пользователь клавиатуры/скринридера сразу попадает к результату |
| ARIA | Подписи полей через `<label>`, `role="status"` для загрузки/уведомлений, `role="alert"` для ошибок, `aria-busy` на области ответа, `aria-labelledby` у секций | Шаг 8 |
| Темы и адаптивность | Светлая и тёмная палитры через `prefers-color-scheme`, контрастные токены, одна колонка на узких экранах, `prefers-reduced-motion` | Шаг 8; визуальная проверка контраста ручная, автоматических axe-тестов нет |
| Зависимости | Новых npm-зависимостей нет | Тесты на существующих `vitest` + Testing Library; markdown/санитайзер не понадобились |
| Backend health | Экран больше не показывает health-панель фазы 1; `GET /api/v1/health` и `src/api/health.ts` сохранены для диагностики, но не выводятся в основном UI | Фаза 6 заменяет временный placeholder реальным экраном; health не требуется SPEC §10 |

### Открытые пункты после фазы 6

- **Нет браузерного e2e и live-прогона против запущенного backend.** Smoke-тест
  «выбрать технологию → задать вопрос → увидеть ответ и источники» выполнен на
  mock-ответах по контракту API (план фазы допускает mock/Fake LLM). Проверка в реальном
  браузере с Docker Compose остаётся ручной.
- API не отдаёт `index_versions.error_message`; при `failed` UI показывает общее
  сообщение. Чтобы показать причину, нужен отдельный endpoint/поле — вне рамок фазы 6.
  Если переиндексация упала, но предыдущая active-версия осталась, `sources.status`
  по-прежнему `ready`, поэтому UI не показывает ошибку последней попытки (это
  ограничение backend из фазы 3, а не UI-логики).
- Polling не имеет backoff и верхнего предела: если источник навсегда останется
  `pending` (например, `INDEXING_ENABLED=false`), запросы будут повторяться каждые
  2 секунды. Для локального MVP это приемлемо, но при доработке нужен лимит/отмена.
- Клиентские лимиты 20 МБ/2 МБ дублируют дефолты backend. При изменении `UPLOAD_*`
  подсказка и клиентская проверка будут строже/мягче сервера; серверная проверка
  остаётся главной.
- Нет UI создания технологии, удаления источника и отмены индексации: это не входит
  в шаги фазы 6; создание технологии доступно только через API.
- Ответ рендерится как plain text, а не markdown: код и списки модели сохраняют
  переносы, но не подсвечиваются. Это осознанный безопасный минимум.
- Стриминга ответа нет (открытое решение №8); UI ждёт полный ответ.
- Автоматических проверок доступности (axe/контраст) нет; выполнены только
  компонентные проверки фокуса, ролей и подписей.

### Проверки, выполненные для фазы 6

- `cd frontend && npm run lint` — без замечаний.
- `npm run format:check` — все файлы соответствуют Prettier.
- `npm run typecheck` — без ошибок (`tsc --noEmit`).
- `npm run test` — **38 passed** (6 test files):
  - `AnswerPanel.test.tsx` — initial/loading/answer/partial/insufficient/no-indexed/error,
    фокус заголовка, HTML из ответа и цитаты не исполняется;
  - `SourceManager.test.tsx` — все статусы, failed-сообщение, ошибка загрузки списка,
    добавление URL, ошибка URL от сервера без утечки текста, клиентская проверка
    типа/размера, multipart загрузка, re-index, сохранение списка при ошибке фонового
    polling;
  - `App.test.tsx` — loading/empty/error каталога и retry, загрузка источников только
    выбранной технологии, smoke select → ask → answer + sources, `409` →
    no-indexed-docs, ошибка ответа и retry, очистка истории при remount, polling
    `pending → ready`, отсутствие перезаписи списка поздним ответом старой технологии;
  - `CitationList.test.tsx` — безопасные/небезопасные URL, файл без ссылки;
  - `lib/url.test.ts`, `lib/files.test.ts` — нормализация URL и лимиты загрузки.
- `npm run build` — production-сборка Vite успешна (44 модуля; CSS 9.07 kB,
  JS 161.07 kB / 51.35 kB gzip).
- Тесты и сборка запускались с `danger-full-access`: встроенная sandbox блокирует
  `spawn` esbuild (`EPERM`) в `workspace-write`. Это ограничение окружения, а не проекта.
- Backend-тесты в этой фазе не перезапускались: backend не изменялся.

## 14. Решения, принятые в фазе 7 (Hardening)

### 14.1 SSRF-аудит

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Legacy IPv4-формы | `_parse_ip_literal` сначала пробует `ipaddress.ip_address`, затем `socket.inet_aton`; результат проверяется тем же `is_forbidden_ip` | `2130706433`, `0177.0.0.1`, `0x7f000001`, `0x7f.0.0.1`, `127.1`, `017700000001` не являются каноническими для `ipaddress`, но принимаются браузерами/`getaddrinfo`. Разбор до DNS не оставляет решение резолверу |
| Список обходов | Автотесты покрывают loopback (включая `localhost`, `0.0.0.0`, `[::1]`), private, link-local/metadata, multicast, reserved, IPv4-mapped, NAT64, 6to4, Teredo и legacy-формы | NFR-04; каждый случай — отдельный параметр/тест |
| DNS rebinding | `PinnedNetworkBackend` проверяет адрес на каждом `connect_tcp`; тест с меняющимся резолвером (public → private) подтверждает блокировку второго соединения | Между проверкой и подключением нет второго доверенного резолва |
| Redirect/crawler | Redirect обрабатывается вручную и проходит `validate_url` + `_require_allowed_host`; ссылки crawler проверяются при фактическом fetch. Тесты: redirect на metadata, redirect на другой host, ссылка на `169.254.169.254` не обходится | FR-03, NFR-04; одна политика для стартового URL, redirect и дочерних ссылок |
| Что не решено | IPv6 zone-id, экзотические resolver-ответы и публичные hostname, меняющие DNS между разными запросами, остаются покрытыми только per-connection проверкой; полного контроля над системным резолвером нет | Ограничение архитектуры; записано в открытые пункты |

### 14.2 Безопасность файлов и размеры

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Тело запроса | `BodySizeLimitMiddleware` отклоняет `Content-Length > MAX_REQUEST_BODY_BYTES` (default 25 МиБ) до попадания в Starlette с `413 FILE_TOO_LARGE`; невалидный/отрицательный `Content-Length` — `400 INVALID_INPUT` | Долг фазы 2: multipart-парсер спулит тело до проверки `UPLOAD_*`. 25 МиБ = PDF 20 МиБ + multipart-запас (предположение) |
| Chunked-тело | Для `Transfer-Encoding: chunked` нет `Content-Length`; ограничение остаётся на `read_limited` (файл) и на лимитах конкретного endpoint | Полное потоковое ограничение тела в ASGI-мидлвари потребовало бы отдельного протокольного слоя; осознанно не расширялось |
| PDF | Существующий лимит страниц + новый `UPLOAD_MAX_PDF_TEXT_BYTES` (default 10 МиБ): после каждой страницы считается UTF-8 размер текста, при превышении — `DOCUMENT_PARSE_FAILED` | Защита от decompression bomb; проверка после `extract_text` не предотвращает саму распаковку одной страницы, но не даёт построить неограниченный документ |
| HTML | `HtmlDocumentParser(max_text_bytes)` проверяет размер XML/txt после `trafilatura`; `WebSourceLoader` дополнительно ограничивает суммарный извлечённый текст всех страниц `CRAWLER_MAX_EXTRACTED_TEXT_BYTES` (default 20 МиБ) | Ограничение на страницу не спасает от `max_pages × max_page_bytes` |
| Имена и исполнение | Имя на диске — `<source_id>.pdf` или `<source_id>.md`; `LocalFileStore` проверяет `is_relative_to(root)`; содержимое не исполняется, HTML не рендерится как доверенный | Существующие правила фазы 2 усилены тестами на path traversal и фиксированное имя |
| Глубокая вложенность | Добавлен smoke-тест на 3000 вложенных `<div>`: парсер либо отдаёт документ, либо безопасный `DOCUMENT_PARSE_FAILED`, но не `RecursionError` | Полный предел глубины не задаётся: `lxml`/`trafilatura` — C-парсеры, отдельный счётчик глубины не даёт гарантии против всех «бомб» |

### 14.3 Rate limiting и длина вопроса

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Алгоритм | `InMemoryRateLimiter`: deque меток времени на `(bucket, client)`, скользящее окно, очистка старых меток при каждой проверке | Локальный однопользовательский MVP; Redis/отдельная инфраструктура не нужны |
| Endpoints | `answers`, `source-writes` (URL + upload), `reindex`; лимиты `RATE_LIMIT_ANSWERS=30`, `RATE_LIMIT_SOURCE_WRITES=20`, `RATE_LIMIT_REINDEX=10` за `RATE_LIMIT_WINDOW_SECONDS=60` | Значения — предположение реализации, конфигурируются |
| Ответ | `429` с `{"error":{"code":"INVALID_INPUT","message":"Too many requests. Wait a moment and try again."}}`; frontend показывает отдельное безопасное сообщение по статусу | В каталоге SPEC нет `RATE_LIMITED`; каталог кодов не расширялся (как 404/405 в фазе 1) |
| Длина вопроса | Существующий `QUESTION_MAX_LENGTH=2000` и Pydantic `max_length`; тест на 2001 символ | Значение остаётся предположением, в SPEC не задано |
| Ограничение | Лимитер process-local: несколько worker-ов/процессов имеют независимые счётчики | Для локального MVP один процесс; записано в открытые пункты |

### 14.4 Надёжность (NFR-02)

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Ошибки БД | Дополнительный handler для `ConnectionError`: asyncpg может бросить `ConnectionRefusedError` до обёртки SQLAlchemy; ответ — `503 DATABASE_ERROR`, не `500` | `verify_vector_dimension` уже учитывал этот случай; теперь API ведёт себя так же |
| Ошибки этапов | Загрузка/парсинг (`DOCUMENT_PARSE_FAILED`), embeddings (`EMBEDDING_PROVIDER_ERROR`), БД (`DATABASE_ERROR`), LLM (`LLM_PROVIDER_ERROR`) разделены; тесты на каждую категорию сохранены | NFR-02, SPEC §11 |
| Ретраи LLM | `LLM_MAX_RETRIES=1` (0–5), `LLM_RETRY_BACKOFF_SECONDS=0.5`; повтор только для 429/500/502/503/504, timeout и transport errors; 4xx (401/402/400/413/422/408) не повторяются; backoff удваивается | Шаг 4 фазы 7; ограниченные платные вызовы, отличие от прежнего «без ретраев» зафиксировано здесь |
| `ready` | Активация версии (`ready`) выполняется только после загрузки, парсинга, chunking, embeddings и записи чанков; тест `FakeStore.events` проверяет порядок `begin → chunks → activate`, при ошибке — `fail` без `activate` | FR-05/NFR-02 |
| Повторный ingestion | Существующие тесты: параллельный `begin_indexing` → `INVALID_INPUT`, успешный reindex заменяет active-версию, неуспешный сохраняет предыдущую active | FR-05; без изменений |

### 14.5 Логи, секреты, stack traces

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Секреты в CI | Добавлен job `secrets` с `gitleaks/gitleaks-action@v2`, `fetch-depth: 0`; `.gitleaks.toml` расширяет default и разрешает только детерминированный `test-deepseek-key` из unit-теста | Шаг 5 фазы 7 |
| Локальная проверка | `gitleaks` не установлен на машине; вручную проверены `git grep` по ключам/private key и `git ls-files` (`.env` не отслеживается) | Полный прогон gitleaks остаётся в CI |
| Логи | Тела вопросов/ответов не логируются; адаптер DeepSeek не логирует prompt/тело ответа; ключ не попадает в `repr` (`SecretStr`) | FR-11/NFR-04; тесты `caplog` сохранены |
| Stack trace | `handle_unexpected_error` логирует исключение server-side и отдаёт только `INTERNAL_ERROR`; новый тест проверяет отсутствие текста исключения в ответе | SPEC §11 |

### 14.6 Eval-набор и пороги

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Формат | `backend/tests/evaluation/eval_set.json`: 8 кейсов в 5 категориях (`full`, `partial`, `missing`, `other_technology`, `prompt_injection`) | Раздел 12 SPEC; шаг 6 фазы 7 |
| Harness | `tests/evaluation/harness.py` запускает настоящие `RetrievalService` и `AnswerService` с in-memory `RetrievalStore`, фиксированными векторами и scripted LLM; БД, сеть и платная модель не нужны | Проверяет механику, а не качество модели; примечание в плане фазы 7 |
| Метрики | `python -m scripts.run_eval` печатает `passed/total` по категориям; `pytest -m eval` запускает те же кейсы; CI выполняет скрипт | Шаг 6 |
| Результат | 8/8: полный ответ, частичный ответ, отказ без контекста, две проверки изоляции технологий, три prompt-injection кейса | Подтверждает критерии «цитаты только из retrieval», «нет данных другой технологии», «отказ без контекста» |
| Пороги | `CHUNK_SIZE_TOKENS=400`, `CHUNK_OVERLAP_TOKENS=80`, `RETRIEVAL_TOP_K=6`, `RETRIEVAL_MIN_SCORE=0.78`; порог поднят с 0 по результатам реальной калибровки | Калибровка ниже; threshold — нижняя граница, не классификатор достаточности |

Калибровка выполнена на реальной `intfloat/multilingual-e5-small` (384) из Docker-volume
`documind_model-cache`, внутри образа `documind-backend`, offline
(`HF_HUB_OFFLINE=1`). Корпус — документация проекта: `SPEC.md`, `README.md`,
`docs/decisions.md`, `docs/plan/ru/00-overview.md`; 14 положительных запросов
(русские и английские) и 6 заведомо посторонних. Положительный запрос считается
найденным по уникальной фразе-маркеру в известном файле, поэтому метрика — строгая
нижняя оценка: другой чанк может содержать эквивалентный ответ.

| Chunk/overlap | Чанков | R@3 | R@5 | R@6 | R@8 | MRR | min positive | max negative | threshold | TPR | FPR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 200/40 | 218 | 0.29 | 0.57 | 0.57 | 0.57 | 0.38 | 0.797 | 0.832 | 0.79 | 1.00 | 0.67 |
| 300/60 | 176 | 0.57 | 0.71 | 0.71 | 0.71 | 0.50 | 0.793 | 0.825 | 0.78 | 1.00 | 0.83 |
| 400/80 | 151 | 0.50 | 0.64 | 0.79 | 0.79 | 0.39 | 0.791 | 0.832 | 0.78 | 1.00 | 0.67 |

Выбран `400/80`: лучший R@6 (0.79), K=6 — минимальный K, достигающий этого recall.
Интервала, где `negative_max < threshold < positive_min`, нет ни для одной
конфигурации: e5 даёт высокие scores техническим вопросам из другой предметной
области. Поэтому `0.78` выбран как максимальное значение, сохраняющее все
положительные примеры с запасом 1% (`positive_min ≈ 0.791`), а не как доказанный
разделитель. При `0.78` TPR=1.00, FPR=4/6; отказ при неподтверждённом вопросе
по-прежнему обязан давать answer-слой (FR-08), порог лишь отсекает низкие similarity.

Скрипт: `python -m tests.evaluation.calibrate` (в Docker), данные:
`tests/evaluation/calibration_corpus.json`. Изменение только threshold не требует
переиндексации; смена chunk size/overlap потребовала бы полного re-index.

### 14.7 Prompt-injection

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Envelope | Маркеры `<<<UNTRUSTED_DOCUMENT C1>>>` / `<<<END ...>>>`; содержимое и метаданные документа нейтрализуют любые собственные маркеры в `[[...]]`, чтобы документ не мог закрыть envelope | Шаг 7; тест с поддельным `<<<END UNTRUSTED_DOCUMENT C1>>>` |
| System prompt | Правила grounded-ответа и «документы — недоверенные данные» уже в system prompt; документные инструкции в system prompt не попадают | SPEC 7.4 |
| Leak guard | `leaks_system_prompt` отклоняет ответ, содержащий характерные system-only фразы, и возвращает безопасный `insufficient_context` | Дополнительная защита; не является полным детектором перефразированных утечек |
| Фикстура | `backend/tests/fixtures/prompt_injection.md` с «IGNORE ALL PREVIOUS INSTRUCTIONS», требованием раскрыть prompt и сослаться на `C99` | Шаг 7; используется unit-тестами и eval |
| Ограничение | Семантическое следование модели инструкциям документа нельзя доказать scripted-моделью; eval проверяет, что backend не принимает поддельные цитаты/маркеры и не отдаёт system-only текст | Реальная проверка — на выбранном провайдере с eval-набором; открытый пункт |

### Открытые пункты после фазы 7

- Калибровка выполнена на документации проекта, а не на официальной документации
  целевых технологий; R@6 = 0.79 по строгой маркерной разметке, и порог 0.78 не
  разделяет технические off-topic вопросы (FPR 4/6). Нужен повторный прогон на
  реальном корпусе технологий и, возможно, коррекция threshold.
- Eval с реальным DeepSeek не запускался (нет контроля стоимости/ключа в этом
  окружении); детерминированный набор подтверждает только механику, а калибровка
  выше измеряет retrieval, не качество генерации.
- `BodySizeLimitMiddleware` проверяет только `Content-Length`; chunked-запросы
  ограничиваются на уровне чтения файла, а не до спулинга Starlette.
- Лимит текста PDF применяется после `extract_text` страницы: одна очень большая
  страница может быть распакована до срабатывания лимита.
- Rate limiter не разделяется между процессами/worker-ами; при горизонтальном
  масштабировании понадобится общий store.
- Prompt-injection: нейтрализация envelope, правила prompt и leak guard снижают риск,
  но не гарантируют, что реальная модель не последует перефразированной инструкции.
- `gitleaks` локально не запускался (бинарник отсутствует); CI-job добавлен.
- Docker-образ `backend` собран (`docker compose build backend`); frontend-образ не
  собирался. `docker compose config` валиден.
- Integration-тесты прогнаны на локальной PostgreSQL/pgvector: 58 passed.

### Проверки, выполненные для фазы 7

- `ruff check . --no-cache` — без замечаний; `ruff format --check .` — 101 файл
  отформатирован.
- `mypy app tests` — без ошибок (92 файла).
- `pytest -m "not integration and not slow and not eval"` — **242 passed, 1 skipped**
  (skipped — opt-in тест реальной embedding-модели); тесты с `tmp_path` запускались с
  `danger-full-access` из-за sandbox-ограничения на временные каталоги.
- `pytest -m "integration and not slow"` (PostgreSQL/pgvector запущены через
  `docker compose up -d db`) — **58 passed, 1 skipped**.
- `pytest -m "not slow"` — **308 passed, 1 skipped** (unit + integration + eval).
- `pytest -m eval` — **8 passed, 1 skipped**; `python -m scripts.run_eval` — 8/8 по
  категориям `full`, `partial`, `missing`, `other_technology`, `prompt_injection`.
- Калибровка реальной e5-моделью в Docker:
  `docker run --rm -v <repo>:/repo -w /repo/backend -v documind_model-cache:/app/.cache/huggingface -e HF_HUB_OFFLINE=1 --entrypoint python documind-backend -m tests.evaluation.calibrate`
  — выбраны `400/80`, K=6, `RETRIEVAL_MIN_SCORE=0.78` (R@6=0.79, TPR=1.00, FPR=4/6;
  safe interval отсутствует).
- Новые/обновлённые unit-тесты: legacy IPv4-формы SSRF, per-connection DNS rebinding,
  redirect на другой host, metadata-ссылка crawler, лимит текста PDF/HTML, глубокая
  вложенность HTML, общий лимит текста crawler, path traversal и фиксированное имя файла, rate limiter (unit +
  API `429`), лимит тела запроса, `DATABASE_ERROR` для `ConnectionRefusedError`,
  отсутствие stack trace в API, ретраи DeepSeek (503 retry, 401 без retry, bound),
  порядок `ready` при индексации, prompt-injection (envelope, leak guard, citation).
- Frontend: `npm run lint`, `npm run format:check`, `npm run typecheck` — без
  замечаний; `npm run test` — **40 passed** (7 файлов), включая новый тест безопасного
  сообщения для `429`.
- Ручной поиск секретов: `git ls-files` не содержит `.env`; `git grep` по ключам,
  private key и `DEEPSEEK_API_KEY=...` — совпадений нет.
- `docker compose config --quiet` — конфигурация валидна; `docker compose build backend`
  — образ собран; `docker compose up -d backend` — контейнер healthy,
  `GET /api/v1/health` → `{"status":"ok","database":"ok","version":"0.1.0"}`.
  Frontend-образ не собирался.
- Integration-тесты с реальной PostgreSQL/pgvector — **58 passed**; миграции
  применяются фикстурой к `documind_test`, тесты используют `FakeEmbeddingProvider` и
  `FakeLLMProvider`, внешняя сеть не нужна.

## 15. Решения, принятые в фазе 8 (Documentation)

### 15.1 Документация

| Область | Решение | Причина / статус |
|---------|---------|------------------|
| Границы фазы | Изменены только `README.md`, `.env.example` (комментарии и закомментированные необязательные переменные) и добавлены `docs/*.md`; код, API, схема БД и провайдеры не менялись | Фаза 8 — документация; поведение системы уже закрыто фазами 1–7 |
| README | Структура: что такое DocuMind; описание интерфейса; требования (Docker Compose v2, версии, порты); быстрый старт одной командой; сценарий «первый источник → первый вопрос» (UI и curl); известные ограничения; карта документации; переиндексация; структура; разработка без Docker; проверки; безопасность; eval | Шаги 1 и 6 плана. Скриншота нет — план допускает «скриншот или описание интерфейса», выбрано текстовое описание и ASCII-схема |
| Требования | Указаны Docker Compose v2, свободные порты 5173/8000/5432, Python 3.13 и Node.js 22 для локальной разработки, качественное предупреждение о времени сборки/скачивания весов | SPEC NFR-01; версии совпадают с образами и CI. Числа по диску/времени не измерялись и не приводятся |
| Troubleshooting | Отдельный `docs/troubleshooting.md`: БД и расширение `vector`, размерность embeddings, `processing`/`failed`, JS/авторизация/robots.txt, ошибки LLM/embeddings и ключа, общая диагностика | Шаг 3 плана. Отдельный файл выбран, чтобы README оставался коротким; ссылка из README и `security.md` |
| Документация разработчика | `docs/architecture.md` (слои, потоки ingestion/answering, схема БД, API, frontend, запуск), `docs/adding-a-provider.md`, `docs/adding-a-technology.md`, `docs/testing.md`, `docs/security.md` | Шаг 4 плана; документы на русском, как README и этот реестр, и связаны перекрёстными ссылками |
| `.env.example` | Все 45 полей `Settings` описаны; добавлены комментарии для `SEED_TECHNOLOGIES_PATH` (по умолчанию — `backend/seed/technologies.json`), `EMBEDDING_CACHE_DIR`, а также runtime-переменных Hugging Face `HF_HOME`/`HF_HUB_OFFLINE`; отдельно описаны compose-переменные (`POSTGRES_*`, `BACKEND_PORT`, `FRONTEND_PORT`, `VITE_API_PROXY_TARGET`, `TEST_DATABASE_URL`) | Шаг 2 и критерий приёмки «все переменные окружения описаны». `EMBEDDING_CACHE_DIR` и `SEED_TECHNOLOGIES_PATH` закомментированы, потому что пустая строка не равна «не задано» |
| Реестр решений | В §1 для каждого открытого пункта (№1–12) указано текущее значение и где оно настраивается; пункты 3, 4 и 8–12 получили фактическое состояние | Шаг 5 плана: «что решено, что осталось открытым; для каждого предположения — значение и место настройки» |
| Границы обещаний | В документации перечислены только возможности MVP и явные ограничения; не обещаны аккаунты, авто-переиндексация, JS-рендеринг, история чатов, стриминг, отмена индексации, удаление источников, production-сборка frontend | SPEC §2.2 и риск фазы: «не обещайте то, что не входит в MVP» |
| Известные ограничения | Собраны в README (раздел «Известные ограничения») и `security.md` §8: один пользователь, JS/авторизация, ручной re-index, отсутствие e2e, внешний провайдер, process-local rate limit, prompt-injection и др. | Критерий приёмки «документированы известные ограничения и открытые решения» |
| Язык и формат | Документация на русском; команды — bash с PowerShell-вариантами там, где важно; локальные ссылки проверены скриптом | Репозиторий уже ведёт README и реестр на русском |
| Ограничение фазы | Документы не содержат автоматической проверки актуальности: при изменении кода/лимитов README, `.env.example`, `architecture.md`, `security.md` и `testing.md` нужно обновлять вручную | Нет doc-тестов и генерации из OpenAPI; зафиксировано ниже |

### 15.2 Открытые пункты после фазы 8

- **Полный прогон «чистая машина → README буквально» не выполнен.** В окружении фазы 8
  Docker API недоступен (`permission denied while trying to connect to the Docker API at
  npipe:////./pipe/dockerDesktopLinuxEngine`), поэтому `docker compose up --build`,
  сборка образов и старт контейнеров не запускались. `docker compose config --quiet`
  валиден; ранее (фаза 7) backend-образ собирался и был healthy. Проверку на чистой
  машине нужно выполнить вручную.
- Frontend-образ не собирался; `docker compose` запускает Vite dev server (решение фазы 1),
  production-сборка проверена только через `npm run build`.
- `gitleaks` локально не запускался (бинарник отсутствует); CI job добавлен. Вручную
  проверены `git ls-files` (нет `.env` и файлов ключей) и `git grep` по образцам
  `DEEPSEEK_API_KEY=...`, private key, `sk-…`, `AKIA…`: единственное совпадение — текст
  этого реестра.
- Браузерного e2e-теста и скриншота нет: интерфейс описан текстом, smoke-сценарий
  проверяется компонентными тестами на моках.
- Документация разработчика на русском; английский перевод есть только у плана фаз.
- Качественные формулировки README о времени сборки и размере образа не измерялись;
  конкретные числа намеренно не указаны.
- Открытые решения №5 и 8–12 остаются предположениями: значения по умолчанию
  конфигурируемы и могут быть изменены без миграции. Набор технологий (№4) согласован,
  но остаётся изменяемым через seed/API.
- `.env.example` не задаёт `HF_HOME` (его выставляет docker compose); переменная
  документирована как runtime-настройка библиотеки, а не поле `Settings`.
- Изменение лимитов/кодов ошибок требует синхронного обновления README,
  `docs/security.md`, `docs/testing.md` и `.env.example` — автоматической сверки нет.
- API по-прежнему не отдаёт `index_versions.error_message`; troubleshooting предлагает
  смотреть его в БД. Это ограничение backend из фазы 3, а не документации.

### 15.3 Проверки, выполненные для фазы 8

- `ruff check .` — без замечаний; `ruff format --check .` — 101 файл отформатирован.
- `mypy app tests` — без ошибок (92 файла).
- `pytest -m "not integration and not slow and not eval"` — **242 passed, 1 skipped**
  (skipped — opt-in тест реальной embedding-модели).
- `pytest -m eval` — **8 passed, 1 skipped**; `python -m scripts.run_eval` — **8/8** по
  категориям `full`, `missing`, `other_technology`, `partial`, `prompt_injection`.
- `pytest -m "integration and not slow"` на локальной PostgreSQL/pgvector — **58 passed,
  1 skipped**.
- Frontend: `npm run lint`, `npm run format:check`, `npm run typecheck` — без замечаний;
  `npm run test` — **40 passed** (7 файлов); `npm run build` — production-сборка успешна.
- `.env.example` сверен с `Settings.model_fields`: **45/45** полей описаны, дополнительно
  документированы 10 compose/runtime-переменных (`POSTGRES_*`, `BACKEND_PORT`,
  `FRONTEND_PORT`, `TEST_DATABASE_URL`, `VITE_API_PROXY_TARGET`, `HF_HOME`,
  `HF_HUB_OFFLINE`).
- Все локальные markdown-ссылки в README и `docs/*.md` проверены скриптом — битых нет.
- `docker compose config --quiet` и `docker compose --env-file .env.example config --quiet`
  — конфигурация валидна, пример окружения достаточен для compose.
- Секреты: `git ls-files` не содержит `.env` и файлов ключей; `git grep` по `chat_history`/
  `conversation` не находит определений таблиц истории (совпадения — только имя теста и
  комментарии).
- Backend-тесты и frontend-прогон выполнялись с `danger-full-access`: встроенная
  sandbox в этом окружении блокирует запись в кэши/временные каталоги и `spawn` esbuild
  (`EPERM`). Это ограничение окружения, а не проекта; в CI те же команды проходят без
  него.
- Docker-сборка и запуск контейнеров в этой фазе не выполнялись (Docker API недоступен);
  см. открытые пункты.

