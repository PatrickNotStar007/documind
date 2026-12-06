# DocuMind

Локальное веб-приложение для ответов на вопросы по технической документации (RAG):
вы выбираете технологию, задаёте вопрос и получаете ответ, основанный только на
проиндексированных фрагментах документации, с ссылками на источники. Если подтверждения
нет, приложение честно сообщает об этом и не отвечает из общих знаний модели.

MVP реализован (фазы 1–7 плана). Этот README и каталог [`docs/`](./docs) — документация
фазы 8: запуск, архитектура, расширение, тестирование, безопасность и troubleshooting.

- Требования: [`SPEC.md`](./SPEC.md)
- План реализации: [`docs/plan/ru/00-overview.md`](./docs/plan/ru/00-overview.md)
- Принятые решения и открытые вопросы: [`docs/decisions.md`](./docs/decisions.md)

## Интерфейс

Один экран, без навигации, Dashboard и истории чатов:

```text
┌──────────────────────────────────────────────┬─────────────────────────────┐
│ DocuMind                                     │ Sources                     │
│                                              │                             │
│ Technology  [ Python ▾ ]                     │ Add documentation URL       │
│                                              │ [https://…]        [Add]    │
│ Question                                     │                             │
│ [ How do I install it?                     ] │ or upload PDF / Markdown    │
│ [ Ask ]                                      │ [ Choose file ]             │
│                                              │                             │
│ Answer                                       │ • docs.python.org  Indexed  │
│ …текст ответа…                               │   [Re-index]                │
│ Sources: 1. Documentation page …             │ • guide.pdf        Indexing │
└──────────────────────────────────────────────┴─────────────────────────────┘
```

- селектор технологии с состояниями загрузки, пустого каталога и ошибки;
- поле вопроса; Enter отправляет, на время запроса кнопка заблокирована;
- область ответа: полный ответ, частичный ответ с блоком `limitations`, недостаток
  контекста, «нет проиндексированных документов», ошибка с кнопкой повтора;
- цитаты рядом с ответом: название, ссылка (если есть), страница PDF, короткий фрагмент;
- правая колонка: добавление URL или PDF/Markdown, статусы индексации, автоматическое
  обновление статусов и Re-index у каждого источника.

Ответ и цитаты отображаются как текст: HTML не исполняется, внешние ссылки открываются с
`rel="noopener noreferrer"`. История живёт только в памяти страницы и исчезает после
обновления.

## Требования

| Что | Версия / примечание |
|---|---|
| Docker | Docker Desktop или Docker Engine с **Docker Compose v2** (команда `docker compose`) |
| Свободные порты | `5173` (frontend), `8000` (backend), `5432` (PostgreSQL); меняются в `.env` |
| Диск и время | образ backend содержит `torch`/`transformers` (для embeddings); первая сборка и скачивание весов модели занимают заметное время |
| Python (без Docker) | 3.13 — та же версия, что в образе и CI |
| Node.js (без Docker) | 22 — та же версия, что в образе и CI |

Docker-образы: `python:3.13-slim` (backend), `pgvector/pgvector:pg16` (БД),
`node:22-alpine` (frontend). Приложение рассчитано на локальный однопользовательский
запуск без аутентификации.

## Быстрый старт

```bash
git clone <repository-url> documind
cd documind
cp .env.example .env
# впишите DEEPSEEK_API_KEY в .env
docker compose up --build
```

`docker compose up --build` — единственная команда запуска: она собирает образы,
поднимает PostgreSQL с pgvector, применяет миграции (entrypoint backend) и запускает API и
frontend.

Если ключа DeepSeek пока нет, поставьте в `.env` `LLM_PROVIDER=fake`: приложение
запустится, но ответы будут фиктивными (fake цитирует первый найденный фрагмент и не
понимает вопрос).

После старта:

- Frontend: <http://localhost:5173>
- Backend health: <http://localhost:8000/api/v1/health>
- PostgreSQL: `localhost:5432`

Остановить: `docker compose down`. Удалить данные (БД, загруженные файлы, кэш модели):
`docker compose down -v`.

Первый запуск embedding-модели скачивает веса `intfloat/multilingual-e5-small` и кэширует
их в volume `model-cache` (`HF_HOME=/app/.cache/huggingface`); в образ веса не
запекаются, повторный запуск их не скачивает.

## Первый источник и первый вопрос

1. Откройте <http://localhost:5173>. В селекторе доступны 7 предустановленных технологий
   (Python, FastAPI, PostgreSQL, React, TypeScript, Docker, SQLAlchemy).
2. Выберите технологию.
3. В колонке **Sources** добавьте официальную документацию: вставьте URL и нажмите
   **Add**, либо загрузите PDF/Markdown. URL должен открываться без авторизации и CAPTCHA.
4. Дождитесь статуса **Indexed** (во время индексации показывается **Indexing**; список
   обновляется автоматически). Первая индексация может занять время: скачиваются веса
   модели, сайт обходится с паузой между запросами.
5. Задайте вопрос и нажмите **Ask**.
6. Прочитайте ответ и цитаты под ним. Если документации недостаточно, появится сообщение
   «Not enough context»; если подтверждена только часть вопроса — «Partial answer» и
   список неподтверждённых частей.
7. При изменении документации запустите **Re-index** у источника.

То же самое через API:

```bash
# создать пользовательскую технологию (необязательно: preset-технологии уже есть)
curl -X POST http://localhost:8000/api/v1/technologies \
  -H "Content-Type: application/json" \
  -d '{"name":"Example Technology","slug":"example-technology"}'

# добавить веб-источник (индексация запускается в фоне)
curl -X POST http://localhost:8000/api/v1/technologies/<technology_id>/sources/url \
  -H "Content-Type: application/json" \
  -d '{"url":"https://docs.example.org/"}'

# список источников и статусов
curl http://localhost:8000/api/v1/technologies/<technology_id>/sources

# ручная переиндексация
curl -X POST http://localhost:8000/api/v1/sources/<source_id>/reindex

# вопрос
curl -X POST http://localhost:8000/api/v1/answers \
  -H "Content-Type: application/json" \
  -d '{"technology_id":"<technology_id>","question":"How do I install it?"}'
```

Ответ содержит `answer`, `insufficient_context`, `limitations` и `sources` с полями
`source_id`, `chunk_id`, `title`, `url`, `page`, `quote`. Недостаток контекста — штатный
`200` с `insufficient_context: true`, а не ошибка. Ошибки возвращаются в едином конверте
`{"error": {"code", "message"}}`; история вопросов и ответов не сохраняется.

## Если что-то не работает

- БД не стартует, нет расширения `vector`;
- неверная размерность embeddings и нужна переиндексация;
- источник застрял в `processing`/`failed`;
- сайт не индексируется (JS, авторизация, robots.txt);
- ошибки DeepSeek/embeddings или неверный ключ.

Разбор — в [`docs/troubleshooting.md`](./docs/troubleshooting.md).

## Известные ограничения

- **Один пользователь, без аутентификации.** Нет аккаунтов, ролей, совместной работы,
  шаринга и multi-tenant; приложение не предназначено для публикации в интернет.
- **История чатов не сохраняется.** Вопросы и ответы живут только в памяти страницы; нет
  таблиц истории в БД и постоянного хранения в браузере.
- **Обновление документации только вручную.** Нет автоматической периодической
  переиндексации, отмены долгой индексации и прогресса. Причина неудачной переиндексации
  доступна только в `index_versions.error_message`, API её не отдаёт.
- **Один вопрос — один запрос.** Предыдущие сообщения не используются как контекст.
- **Веб-источники:** только HTML; JavaScript-rendered сайты, страницы за авторизацией и
  CAPTCHA не поддерживаются. Crawler ходит только внутри домена стартового URL, с
  ограничениями глубины, числа страниц, размера и паузой между запросами; учитывает
  `robots.txt`. Локальные и приватные адреса блокируются SSRF-guard.
- **Файлы:** только PDF и Markdown; PDF ограничен размером, числом страниц и объёмом
  извлечённого текста.
- **Ответы зависят от документации и модели.** `RETRIEVAL_MIN_SCORE` — нижняя граница
  similarity, а не классификатор достаточности; порог откалиброван на документации
  проекта, для официальной документации целевых технологий калибровку стоит повторить.
- **Prompt-injection не исключён полностью:** разделители, правила промпта и leak guard
  снижают риск, но не гарантируют, что реальная модель не последует переформулированной
  инструкции из документа.
- **Нет стриминга** ответа, отмены генерации и подсветки markdown/кода: ответ выводится
  как обычный текст после полного завершения.
- **UI не создаёт и не удаляет технологии/источники.** Технология создаётся через API или
  seed-файл; удаление источников не входит в MVP.
- **Внешний провайдер.** При `LLM_PROVIDER=deepseek` вопрос и найденные фрагменты
  отправляются в DeepSeek API; для приватной документации это осознанный компромисс.
- **Rate limiting в памяти процесса** и не разделяется между worker-ами; для локального
  однопользовательского запуска этого достаточно.
- **Нет браузерного e2e-теста** против запущенного backend: smoke-сценарий проверен на
  моках по контракту API, ручная проверка в браузере остаётся за разработчиком.

## Документация

| Документ | О чём |
|---|---|
| [`docs/architecture.md`](./docs/architecture.md) | слои, сервисы, потоки ingestion и answering, схема БД, API, frontend |
| [`docs/adding-a-provider.md`](./docs/adding-a-provider.md) | как добавить LLM- или embedding-провайдера |
| [`docs/adding-a-technology.md`](./docs/adding-a-technology.md) | как расширить каталог технологий |
| [`docs/testing.md`](./docs/testing.md) | unit, integration, eval, model-тесты, CI |
| [`docs/security.md`](./docs/security.md) | SSRF-политика, лимиты, недоверенный контент, секреты |
| [`docs/troubleshooting.md`](./docs/troubleshooting.md) | типичные сбои и диагностика |
| [`docs/decisions.md`](./docs/decisions.md) | реестр решений, предположений и открытых вопросов |

## Переиндексация после миграции

Миграция `0004_embedding_dimension` намеренно удаляет `document_chunks` и `index_versions`
и сбрасывает `sources` в `pending`, потому что векторы старой модели несовместимы с 384
измерениями. Технологии, источники и загруженные файлы сохраняются. После
`docker compose up --build` запустите переиндексацию каждого источника (UI или
`POST /api/v1/sources/<source_id>/reindex`).

## Структура

```text
backend/    FastAPI: app/api, app/application, app/domain, app/infrastructure
frontend/   React + TypeScript + Vite (strict)
db/init/    Инициализация PostgreSQL (тестовая БД и расширение vector)
docs/       Документация разработчика, план фаз и реестр решений
scripts/    Вспомогательные скрипты (pre-commit: кросс-платформенный запуск npm)
```

## Разработка без Docker

Нужны **Python 3.13** и **Node.js 22** — те же версии, что в образах и CI.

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

В PowerShell:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://documind:change-me@localhost:5432/documind"
```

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
pytest -m "not integration and not slow and not eval"  # без БД и весов
pytest -m eval                                         # детерминированный eval
python -m scripts.run_eval                             # метрики по категориям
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

Те же проверки выполняет CI (`.github/workflows/ci.yml`); тест с реальной моделью в CI не
запускается. Подробности и маркеры — в [`docs/testing.md`](./docs/testing.md).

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

## Безопасность и лимиты

- SSRF-guard проверяет все адреса DNS, включая десятичные/восьмеричные/hex-формы IPv4,
  IPv4-mapped IPv6, NAT64, 6to4 и Teredo; соединение идёт на уже проверенный IP, а redirect
  и ссылки crawler проходят ту же политику.
- Загрузки ограничены размером тела запроса, размером файла, числом страниц PDF и объёмом
  извлечённого текста (защита от decompression bomb). Crawler дополнительно ограничен
  числом страниц, глубиной, размером страницы и общим объёмом текста.
- `POST /answers`, добавление источников и Re-index ограничены скользящим окном на
  клиента. При превышении возвращается `429` с безопасным сообщением; в каталоге кодов
  SPEC нет отдельного `RATE_LIMITED`, поэтому используется `INVALID_INPUT`.
- DeepSeek-адаптер делает ограниченное число повторов только для временных ошибок
  (429/5xx/сеть). Число повторов и задержка задаются переменными окружения.
- Тела вопросов и ответов не логируются; ключи хранятся только в `.env`.
- В CI добавлен `gitleaks`; локально: `gitleaks detect --source . --redact`.

Полная политика — [`docs/security.md`](./docs/security.md).

## Eval-набор

Детерминированный набор проверяет механику answer pipeline без сети и платной модели:

```bash
cd backend
python -m scripts.run_eval          # метрики по категориям
pytest -m eval                      # те же кейсы как pytest
```

Категории: полный ответ, частичный ответ, отсутствие ответа, вопрос о другой технологии и
prompt-injection. Набор проверяет изоляцию технологий, отказ без контекста, валидность
цитат и защиту от подделки prompt-envelope.

`RETRIEVAL_MIN_SCORE=0.78`, `RETRIEVAL_TOP_K=6` и chunk size/overlap `400/80`
откалиброваны на реальной e5-модели и документации проекта (см. §14.6 в
[`docs/decisions.md`](./docs/decisions.md)). Порог — нижняя граница similarity, а не
классификатор достаточности: технические вопросы из другой области всё ещё могут проходить
порог, поэтому answer-слой обязан отказывать без подтверждения. Для официальной
документации целевых технологий калибровку стоит повторить.

## Правила

- Секреты — только в переменных окружения (`.env`, не коммитится).
- Ошибки API — единый формат `{"error": {"code", "message"}}`.
- Ответы формируются только по фрагментам, найденным retrieval; backend проверяет, что
  каждая цитата принадлежит текущей выдаче, а источники собираются из БД, не из ответа
  модели.
- История чатов не сохраняется; тела запросов и ответов не логируются.
- Источник истины по требованиям — `SPEC.md`; принятые решения и предположения —
  [`docs/decisions.md`](./docs/decisions.md).
