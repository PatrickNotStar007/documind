# Как добавить провайдера LLM или embeddings

DocuMind обращается к моделям только через порты `domain`, поэтому новый провайдер — это
адаптер в `app/infrastructure` плюс ветка в фабрике и настройки. Retrieval, построение
промпта, API и UI менять не нужно (SPEC FR-10).

Интерфейсы:

- LLM — `app/domain/llm.py`: `LLMProvider.generate(LLMRequest) -> LLMResponse`;
- embeddings — `app/domain/ingestion.py`: `EmbeddingProvider` с `model_name`,
  `dimension`, `embed_documents`, `embed_query`.

Актуальный пример LLM-адаптера — `app/infrastructure/llm.py` (`DeepSeekLLMProvider`),
embedding-адаптера — `app/infrastructure/embeddings.py`
(`SentenceTransformerEmbeddingProvider`).

## 1. Провайдер LLM

### Шаг 1. Настройки

Добавьте поля в `Settings` (`app/infrastructure/config.py`) и опишите их в
[`.env.example`](../.env.example):

- имя провайдера (значение `LLM_PROVIDER`);
- ключ — `SecretStr | None`, чтобы он не попадал в `repr` и логи;
- base URL и модель, если применимо;
- таймаут и параметры генерации, если провайдер их поддерживает.

Не задавайте секреты в коде и не добавляйте значения по умолчанию с реальными ключами.

### Шаг 2. Адаптер

Создайте класс, реализующий `LLMProvider` (Protocol из `app/domain/llm.py`):

```python
class ExampleLLMProvider:
    @property
    def model_name(self) -> str:
        """Несекретный идентификатор для логов, например example:model-v1."""
        return "example:model-v1"

    async def generate(self, request: LLMRequest) -> LLMResponse:
        # request.system_prompt / request.user_prompt уже собраны application-слоем.
        # request.response_schema — JSON Schema ожидаемого объекта.
        ...
        return LLMResponse(content=raw_text)
```

Требования к адаптеру:

- **Контракт.** `generate` возвращает сырой текст модели; backend сам валидирует его
  Pydantic-схемой `ModelAnswer` и при невалидном JSON делает одну повторную попытку.
  Не пытайтесь «исправлять» ответ модели внутри адаптера.
- **Схема.** Если у провайдера есть нативный structured output, передайте
  `request.response_schema`; в остальных случаях достаточно инструкции в промпте.
- **Таймаут.** Ограничьте один вызов (в DeepSeek-адаптере —
  `LLM_REQUEST_TIMEOUT_SECONDS`); `AnswerService` дополнительно оборачивает вызов в
  `asyncio.timeout`.
- **Повторы.** Повторяйте только временные ошибки (429/5xx, сеть) и только если это
  явно разрешено настройками; не повторяйте 4xx (неверный ключ, баланс, отклонённый
  запрос), чтобы не делать скрытые платные вызовы.
- **Ошибки.** Ожидаемые сбои — `AppError(ErrorCode.LLM_PROVIDER_ERROR, безопасное
  сообщение)`. Текст исключения, тело ответа провайдера и ключ не должны попадать ни в
  ответ, ни в лог. Пример маппинга статусов — `_deepseek_message_for_status`.
- **Логи.** Не логируйте prompt, вопрос, ответ модели и заголовок `Authorization`.
- **Секреты.** Ключ читайте только из `SecretStr` в момент создания адаптера.

### Шаг 3. Фабрика

Добавьте ветку в `build_llm_provider` (`app/infrastructure/llm.py`):

- `LLM_PROVIDER=<имя>` создаёт адаптер;
- отсутствие обязательного ключа или неизвестное имя — `AppError(LLM_PROVIDER_ERROR)`,
  приложение не стартует;
- никакого «тихого» fallback на `FakeLLMProvider` или общие знания модели: это нарушает
  grounded-инвариант.

`FakeLLMProvider` оставьте для тестов и offline-разработки.

### Шаг 4. Тесты

Добавьте unit-тесты адаптера с `httpx.MockTransport` (или внедряемым клиентом), как в
`backend/tests/test_deepseek_provider.py`:

- URL/endpoint, заголовок авторизации, модель, `response_format`, параметры генерации;
- маппинг HTTP-статусов и сетевых ошибок в `LLM_PROVIDER_ERROR`;
- таймаут и отсутствие ключа в логах (`caplog`);
- валидация base URL и обязательность ключа при выборе провайдера.

Тесты не должны ходить в сеть: реальный вызов — только отдельный ручной smoke-тест.

### Шаг 5. Документация

Обновите `README.md` (какой провайдер используется), `.env.example` и
[`decisions.md`](./decisions.md): провайдер, модель, ограничения, открытые риски.

## 2. Провайдер embeddings

Embedding-провайдер сложнее: его векторы физически лежат в активном индексе, поэтому
смена модели — это миграция и полная переиндексация, а не только правка конфигурации.

### Шаг 1. Адаптер

Реализуйте `EmbeddingProvider`:

```python
class ExampleEmbeddingProvider:
    @property
    def model_name(self) -> str:
        # Сохраняется в index_versions; должен однозначно идентифицировать модель.
        return "example-model-v1"

    @property
    def dimension(self) -> int:
        return 768

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        # Порядок результатов обязан совпадать с порядком texts.
        ...

    async def embed_query(self, text: str) -> list[float]:
        ...
```

Требования:

- **Порядок и размер батча.** `embed_documents` возвращает вектор на каждый текст в том
  же порядке; `IndexingService` дополнительно проверяет количество и размерность.
- **Нормализация и проверки.** Векторы должны быть L2-нормализованы (retrieval использует
  cosine); нефинитные и нулевые векторы — `EMBEDDING_PROVIDER_ERROR`. См.
  `_to_vectors` в существующем адаптере.
- **Асинхронность.** Блокирующий инференс запускайте через `asyncio.to_thread`, иначе
  FastAPI-процесс перестанет отвечать.
- **Ленивая загрузка.** Не загружайте веса при старте приложения: startup не должен
  зависеть от сети, а тесты — скачивать модель.
- **Ошибки.** Загрузка модели и инференс — `EMBEDDING_PROVIDER_ERROR` с безопасным
  сообщением; не логируйте тексты документов.
- **Имя модели.** Не переиспользуйте `model_name` другой модели (включая `fake`):
  `index_versions.embedding_model` — единственный признак совместимости векторов.
  Fake-провайдер поэтому добавляет префикс `fake:`.

### Шаг 2. Размерность

1. Добавьте модель в `_KNOWN_MODEL_DIMENSIONS` (`app/infrastructure/embeddings.py`),
   чтобы `build_embedding_provider` проверял `EMBEDDING_DIM` без загрузки весов.
2. Добавьте ветку в `build_embedding_provider`.
3. Для новой размерности нужна миграция столбца `document_chunks.embedding`
   (`vector(<dim>)`), аналогичная `0004_embedding_dimension`. На старте
   `verify_vector_dimension` сравнивает тип столбца с `EMBEDDING_DIM` и падает при
   несовпадении.
4. После миграции **все** источники требуют ручного Re-index: старые векторы
   несовместимы. Автоматического пакетного re-index нет.

### Шаг 3. Конфигурация

- `EMBEDDING_PROVIDER=<имя>`, `EMBEDDING_MODEL`, `EMBEDDING_DIM`,
  `EMBEDDING_BATCH_SIZE`, при необходимости `EMBEDDING_CACHE_DIR`.
- Порог `RETRIEVAL_MIN_SCORE` зависит от модели: после смены пересмотрите его на
  eval/калибровке (см. [`decisions.md`](./decisions.md) §14.6).
- Не смешивайте модели в одном активном индексе: retrieval вернёт
  `EMBEDDING_PROVIDER_ERROR`, пока источники не переиндексированы.

### Шаг 4. Тесты

- Unit-тесты с подменённым encoder (интерфейс `SentenceEncoder`): префиксы
  `query:`/`passage:`, нормализация, порядок, `batch_size`, размерность, ошибки.
- Интеграционные тесты retrieval и индексации используют `FakeEmbeddingProvider` и не
  скачивают веса.
- Тест с реальной моделью — опциональный (`RUN_MODEL_TESTS=1`, маркер `model`), в CI не
  запускается.

## 3. Чек-лист «не сломать инварианты»

- [ ] application/domain не импортируют SDK и `httpx` нового провайдера.
- [ ] `generate`/`embed_*` возвращают данные в ожидаемом формате, ошибки нормализованы в
  `AppError` с безопасным сообщением.
- [ ] Ключи и тексты промптов не попадают в логи и ответы API.
- [ ] Для embeddings: новое `model_name`, проверка размерности, миграция и полная
  переиндексация.
- [ ] Добавлены unit-тесты, обновлены `.env.example`, `README.md`, `docs/decisions.md`.
- [ ] `ruff`, `mypy`, `pytest` проходят (см. [`testing.md`](./testing.md)).
