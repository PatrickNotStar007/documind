# DocuMind

Локальное веб-приложение для ответов на вопросы по технической документации (RAG).
Требования — в [`SPEC.md`](./SPEC.md), план реализации — в [`docs/plan/ru/00-overview.md`](./docs/plan/ru/00-overview.md).

Текущее состояние: **фаза 7 (Hardening)** — каталог, источники, индексация, retrieval,
grounded-ответы и UI работают; добавлены SSRF-аудит, лимиты загрузок и crawler, rate
limiting, ограниченные ретраи провайдера, eval-набор и проверки prompt-injection.
Недостаток контекста — штатный ответ `200` с `insufficient_context: true`, а не ошибка.

LLM: **DeepSeek API** (`deepseek-flash`, OpenAI-compatible) через
`DeepSeekLLMProvider`. Ключ задаётся в `DEEPSEEK_API_KEY`; без него backend не стартует
при `LLM_PROVIDER=deepseek`. Для offline-разработки и тестов используйте
`LLM_PROVIDER=fake` — fake не понимает вопрос и цитирует первый найденный фрагмент.

> После обновления на фазу 4 миграция `0004_embedding_dimension` удаляет старые
> fake-векторы и переводит все источники в `pending`. Это ожидаемо: **все источники
> нужно переиндексировать** (см. ниже).

## Быстрый старт

```bash
cp .env.example .env      # впишите DEEPSEEK_API_KEY
docker compose up --build
```

Если ключа DeepSeek пока нет, поставьте `LLM_PROVIDER=fake` в `.env`: приложение
запустится, но ответы будут фиктивными.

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

### Ответ на вопрос

`POST /api/v1/answers` выполняет независимый вопрос-ответ: retrieval ограничен выбранной
технологией и активными индексами, а цитаты проверяются на backend.

```bash
curl -X POST http://localhost:8000/api/v1/answers \
  -H "Content-Type: application/json" \
  -d '{"technology_id":"<technology_id>","question":"How do I install it?"}'
```

Ответ содержит `answer`, `insufficient_context`, `limitations` и `sources` с полями
`source_id`, `chunk_id`, `title`, `url`, `page`, `quote`. Если релевантных фрагментов нет,
возвращается `200` с `insufficient_context: true` и безопасным сообщением; история
вопросов и ответов не сохраняется. Ошибка DeepSeek (неверный ключ, баланс, rate limit,
недоступность) возвращается как `502` с кодом `LLM_PROVIDER_ERROR` и безопасным
сообщением.

## Интерфейс

Один экран на http://localhost:5173:

- селектор технологии с состояниями загрузки, пустого каталога и ошибки;
- поле вопроса и кнопка отправки (Enter тоже отправляет; на время запроса кнопка
  заблокирована);
- область ответа с состояниями: полный ответ, частичный ответ с блоком
  `limitations`, недостаток контекста, «нет проиндексированных документов» и ошибка с
  кнопкой повтора;
- цитаты рядом с ответом: название, ссылка (если есть), страница PDF и короткий фрагмент;
- правая колонка «Sources»: добавление URL или PDF/Markdown, статусы индексации,
  автоматическое обновление статусов (polling) и кнопка Re-index у каждого источника.

Ответ модели отображается как текст: HTML из ответа и цитат не исполняется, внешние
ссылки открываются с `rel="noopener noreferrer"`. История чата живёт только в памяти
страницы и исчезает после обновления. Подробности решений и ограничений — в
[`docs/decisions.md`](./docs/decisions.md).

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

## Безопасность и лимиты

- SSRF-guard проверяет все адреса DNS, включая десятичные/восьмеричные/hex-формы
  IPv4, IPv4-mapped IPv6, NAT64, 6to4 и Teredo; соединение идёт на уже проверенный IP,
  а redirect и ссылки crawler проходят ту же политику.
- Загрузки ограничены по размеру тела запроса, размеру файла, числу страниц PDF и
  объёму извлечённого текста (защита от decompression bomb). Crawler дополнительно
  ограничен числом страниц, глубиной, размером страницы и общим объёмом текста.
- `POST /answers`, добавление источников и Re-index ограничены скользящим окном на
  клиента. При превышении возвращается `429` с безопасным сообщением; в каталоге кодов
  SPEC нет отдельного `RATE_LIMITED`, поэтому используется `INVALID_INPUT`.
- DeepSeek-адаптер делает ограниченное число повторов только для временных ошибок
  (429/5xx/сеть). Число повторов и задержка задаются переменными окружения.
- Тела вопросов и ответов не логируются; ключи хранятся только в `.env`.
- В CI добавлен `gitleaks`; локально: `gitleaks detect --source . --redact`.

## Eval-набор

Детерминированный набор проверяет механику answer pipeline без сети и платной модели:

```bash
cd backend
python -m scripts.run_eval          # метрики по категориям
pytest -m eval                      # те же кейсы как pytest
```

Категории: полный ответ, частичный ответ, отсутствие ответа, вопрос о другой
технологии и prompt-injection. Набор проверяет изоляцию технологий, отказ без
контекста, валидность цитат и защиту от подделки prompt-envelope.

`RETRIEVAL_MIN_SCORE=0.78`, `RETRIEVAL_TOP_K=6` и chunk size/overlap `400/80`
откалиброваны на реальной e5-модели и документации проекта (см. §14.6 в
[`docs/decisions.md`](./docs/decisions.md)). Порог — нижняя граница similarity, а не
классификатор достаточности: технические вопросы из другой области всё ещё могут
проходить порог, поэтому answer-слой обязан отказывать без подтверждения. Для
официальной документации целевых технологий калибровку стоит повторить.

## Правила

- Секреты — только в переменных окружения (`.env`, не коммитится).
- Ошибки API — единый формат `{"error": {"code", "message"}}`.
- Ответы формируются только по фрагментам, найденным retrieval; backend проверяет, что
  каждая цитата принадлежит текущей выдаче, а источники собираются из БД, не из ответа
  модели.
- История чатов не сохраняется; тела запросов и ответов не логируются.
- Источник истины по требованиям — `SPEC.md`; принятые решения и предположения —
  [`docs/decisions.md`](./docs/decisions.md).
