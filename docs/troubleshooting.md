# Troubleshooting

Типичные проблемы локального запуска DocuMind и способы их диагностики. Все команды
выполняются из корня репозитория, если не указано иное. Политика безопасности и лимиты
описаны в [`security.md`](./security.md), переменные окружения — в
[`.env.example`](../.env.example).

## 1. База данных не стартует или нет расширения `vector`

**Симптомы.** Контейнер `db` не поднимается; backend перезапускается с ошибкой миграции;
`GET /api/v1/health` отвечает `503` с кодом `DATABASE_ERROR`; в логах backend
`alembic upgrade head` завершается ошибкой про расширение `vector`.

**Причины и что делать.**

1. **Порт `5432` занят другим PostgreSQL.** `docker compose up` завершится ошибкой
   «port is already allocated». Проверьте:

   ```bash
   docker compose logs db
   docker compose ps
   ```

   Задайте другой `POSTGRES_PORT` в `.env` (например, `5433`), пересоздайте контейнер и
   обновите `DATABASE_URL` для запуска backend без Docker.

2. **Обычный PostgreSQL вместо pgvector.** Миграция `0001_enable_pgvector` выполняет
   `CREATE EXTENSION vector`. Образ `pgvector/pgvector:pg16` содержит расширение, а
   сторонний PostgreSQL — только если pgvector установлен. Ошибка миграции означает, что
   расширения нет: используйте образ из `docker-compose.yml` или установите pgvector в
   своей СУБД.

3. **Расширение не создано в базе интеграционных тестов.** Скрипт
   `db/init/01-create-test-db.sql` создаёт `documind_test` и расширение `vector`, но
   выполняется только при **первой** инициализации тома `db-data`. Если том уже создан
   без этого файла, выполните вручную:

   ```bash
   docker compose exec db psql -U documind -d documind_test -c "CREATE EXTENSION IF NOT EXISTS vector;"
   ```

4. **Пароль с символами, требующими URL-кодирования.** `POSTGRES_PASSWORD` подставляется
   в `DATABASE_URL`; используйте буквы, цифры и `- _ . ~`. При смене пароля старый том
   `db-data` хранит прежние учётные данные: либо `docker compose down -v`, либо смените
   пароль внутри БД.

5. **БД ещё не готова.** Backend ждёт `service_healthy` для `db`, но при ручном запуске
   uvicorn на хосте сначала поднимите БД и примените миграции:

   ```bash
   docker compose up -d db
   cd backend && alembic upgrade head
   ```

**Проверка.** `docker compose exec db psql -U documind -d documind -tAc "SELECT extname FROM pg_extension WHERE extname = 'vector'"` должен вывести `vector`.

## 2. Неверная размерность embeddings: нужна переиндексация

**Симптомы.**

- Backend не стартует, в логах `EMBEDDING_PROVIDER_ERROR`:
  - `The embedding model requires EMBEDDING_DIM=384.` — `EMBEDDING_DIM` не совпадает с
    известной размерностью модели;
  - `The pgvector column dimension does not match EMBEDDING_DIM. Apply the current
    migration and re-index the sources.` — столбец `document_chunks.embedding` в БД
    остался от другой размерности (не применена миграция).
- Ответ на вопрос возвращает `502 EMBEDDING_PROVIDER_ERROR`:
  `The active index was built with a different embedding model. Re-index the sources.` —
  активный индекс построен другой моделью.

**Почему так.** Размерность вектора должна совпадать у модели, `EMBEDDING_DIM` и столбца
pgvector. Смешивать embeddings разных моделей в одном активном индексе нельзя
(SPEC 7.2), поэтому несовпадение — ошибка, а не пустая выдача.

**Что делать.**

1. Сверьте `EMBEDDING_MODEL`, `EMBEDDING_DIM` и миграцию: для
   `intfloat/multilingual-e5-small` размерность 384 (миграция `0004_embedding_dimension`).
2. Если миграция не применена, примените её: `docker compose up --build` (entrypoint
   выполняет `alembic upgrade head`) или `cd backend && alembic upgrade head`.
3. Если менялась модель или размерность, нужна **новая миграция** для столбца `vector` и
   полная переиндексация всех источников: старые векторы несовместимы с новой моделью.
   После изменения модели запустите Re-index для каждого источника (UI) или:

   ```bash
   curl -X POST http://localhost:8000/api/v1/sources/<source_id>/reindex
   ```

   Автоматического пакетного re-index нет.
4. При смене embedding-модели пересмотрите `RETRIEVAL_MIN_SCORE`: порог зависит от
   модели (см. [`decisions.md`](./decisions.md) §14.6).

## 3. Источник застрял в `processing` или `failed`

**Статусы.** `pending` — источник создан, индексация ещё не началась; `processing` —
идёт индексация; `ready` — есть активный индекс; `failed` — индексации нет и активного
индекса не было.

**Что проверить.**

1. **Индексация выключена.** При `INDEXING_ENABLED=false` новые источники навсегда
   остаются в `pending`, а Re-index отвечает ошибкой. Верните `true` и перезапустите
   backend.
2. **Долгая индексация.** Первый запуск скачивает веса embedding-модели и может занять
   минуты; crawl сайта ограничен `CRAWLER_MAX_PAGES` и паузой
   `CRAWLER_REQUEST_DELAY_SECONDS` (по умолчанию 100 страниц и 1 с). Это не зависание.
3. **Backend перезапускался во время индексации.** При старте незавершённые версии
   переводятся в `failed` («Indexing was interrupted by a server restart.»), а источник —
   в `ready` (если остался прежний активный индекс) или `failed`. Перезапустите backend и
   проверьте статус.
4. **Параллельный Re-index.** Пока источник в `processing`, повторный Re-index
   отклоняется с `400 INVALID_INPUT` («Indexing is already running for this source.»).
   Дождитесь завершения.
5. **Причина ошибки.** API отдаёт только статус источника; текст ошибки версии лежит в
   `index_versions.error_message`. Посмотрите его:

   ```bash
   docker compose exec db psql -U documind -d documind -c \
     "SELECT s.id, s.status, v.status AS version, v.error_message, v.created_at
      FROM sources s LEFT JOIN index_versions v ON v.source_id = s.id
      ORDER BY v.created_at DESC NULLS LAST;"
   ```

   Исправьте причину (URL, доступность файла, лимиты, ключ/модель) и нажмите Re-index.
6. **Предыдущий индекс сохранён.** Неудачная переиндексация не удаляет последний активный
   индекс: источник может остаться `ready`, а ответы продолжат работать. Причина неудачи
   видна только в `index_versions`.

Если статус `failed` после успешной ранее индексации, файл-источник не удалён: для PDF и
Markdown Re-index читает его заново, для веб-источника страницы скачиваются повторно.

## 4. Сайт не индексируется (JS, авторизация, robots.txt)

Проверьте `index_versions.error_message` (см. §3) — там будет `DOCUMENT_PARSE_FAILED`,
`SOURCE_FETCH_FAILED` или `URL_NOT_ALLOWED`.

| Причина | Признак | Что делать |
|---|---|---|
| JavaScript-rendered документация | Страница скачана, но текста нет → `DOCUMENT_PARSE_FAILED` | Не поддерживается: crawler не исполняет JS. Используйте PDF/Markdown или статическую версию docs |
| Вход, CAPTCHA, сложный анти-бот | `401/403` или страница-заглушка без текста → `SOURCE_FETCH_FAILED` / `DOCUMENT_PARSE_FAILED` | Не поддерживается. Пользовательский URL должен открываться без авторизации |
| `robots.txt` запрещает обход | Источник не индексируется при `CRAWLER_RESPECT_ROBOTS_TXT=true` | Проверьте `robots.txt` сайта. Отключение — осознанное решение, по умолчанию включено |
| Локальный/приватный адрес | Источник создаётся (`201`), но индексация падает с `URL_NOT_ALLOWED` в `index_versions` | SSRF-guard блокирует loopback, private, link-local, metadata и нестандартные формы IP. Внутренняя документация не поддерживается |
| Redirect на другой host | Индексация падает с `URL_NOT_ALLOWED` | Crawler ходит только по домену стартового URL; укажите конечный официальный адрес |
| Не HTML | `SOURCE_FETCH_FAILED` | Разрешены `text/html` и `application/xhtml+xml`; ссылка на PDF/архив не индексируется как веб-страница |
| Не хватает глубины/страниц | Проиндексирована только часть сайта | Увеличьте `CRAWLER_MAX_DEPTH` / `CRAWLER_MAX_PAGES` (осторожно: это влияет на время и нагрузку) |
| Страница больше лимита | `SOURCE_FETCH_FAILED` | `CRAWLER_MAX_PAGE_BYTES` (5 МиБ) или общий `CRAWLER_MAX_EXTRACTED_TEXT_BYTES` |
| Ссылки на внешний домен | Пропускаются | Ограничение FR-03: обход только внутри домена стартового URL |

Если ни один вариант не подходит, проверьте стартовый URL вручную (`curl -I URL`):
статус, `Content-Type`, наличие текста в HTML.

При добавлении URL API проверяет только схему `http(s)` и наличие хоста (`400
URL_NOT_ALLOWED`); проверки DNS/адресов, redirect и content-type выполняются при
индексации, поэтому их причина видна в `index_versions.error_message`, а не в ответе на
создание источника.

## 5. Ошибки провайдера LLM/embeddings и неверный ключ

### LLM (DeepSeek)

| Симптом | Причина | Действие |
|---|---|---|
| Backend не стартует: `DEEPSEEK_API_KEY is not configured.` | `LLM_PROVIDER=deepseek` без ключа | Впишите ключ в `.env` или поставьте `LLM_PROVIDER=fake` для offline |
| `502 LLM_PROVIDER_ERROR`: «rejected the API key» | Ключ неверный или отозван | Проверьте `DEEPSEEK_API_KEY` |
| «insufficient balance» | Нет средств на аккаунте | Пополните баланс или смените провайдера/ключ |
| «rate-limited» / «temporarily unavailable» | Лимит или сбой на стороне провайдера | Адаптер делает ограниченные повторы (`LLM_MAX_RETRIES`, `LLM_RETRY_BACKOFF_SECONDS`); повторите позже |
| «did not respond in time» | Таймаут `LLM_REQUEST_TIMEOUT_SECONDS` | Увеличьте таймаут или проверьте сеть |
| `The language model provider returned an invalid response.` | Модель вернула не JSON по схеме после одной повторной попытки | Повторите вопрос; при устойчивом повторении проверьте `DEEPSEEK_MODEL` |

Ключ не логируется и не возвращается в API. Тело ответа провайдера тоже не отдаётся
клиенту — смотрите только серверный лог.

### Embeddings (sentence-transformers)

| Симптом | Причина | Действие |
|---|---|---|
| `The embedding model could not be loaded.` при первой индексации | Нет сети/кэша весов, заблокирован Hugging Face, не хватает места | Проверьте сеть и том `model-cache`; при offline-режиме задайте локальный каталог `EMBEDDING_CACHE_DIR` и `HF_HUB_OFFLINE=1` |
| `The embedding model runtime is not installed.` | В окружении нет `sentence-transformers`/`torch` | `pip install -r requirements.txt` или пересоберите образ |
| `EMBEDDING_PROVIDER_ERROR` про `EMBEDDING_DIM` или активную модель | См. §2 | Сверьте размерность и переиндексируйте |
| Индексация очень долго на первом источнике | Скачивание весов модели | Дождитесь окончания; веса кэшируются в `HF_HOME`/`model-cache` |

Для полностью локальной проверки без сети используйте `EMBEDDING_PROVIDER=fake` (только
для тестов: векторы детерминированные, но семантически бессмысленные).

## Диагностика в целом

1. `docker compose ps` — состояние сервисов и healthchecks.
2. `docker compose logs backend --tail=200` — ошибки старта, миграций, провайдеров.
3. `curl http://localhost:8000/api/v1/health` — `{"status":"ok","database":"ok",...}`;
   `503` означает проблему БД.
4. `curl http://localhost:8000/api/v1/technologies` — пустой список означает, что seed не
   применился (например, БД была недоступна на старте); перезапустите backend.
5. `docker compose exec db psql -U documind -d documind -c "\dt"` — таблицы `technologies`,
   `sources`, `index_versions`, `document_chunks`.

Если ошибка не описана здесь, приложите к обращению код ошибки API (`{"error":{"code"}}`)
и запись из `index_versions.error_message`; тексты вопросов и ответов в логах намеренно
отсутствуют.
