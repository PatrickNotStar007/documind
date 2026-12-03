# Фаза 2 — Catalog & Sources

**Спецификация:** FR-01, FR-02, разделы 8, 9, 11
**Зависит от:** фаза 1
**Цель:** модель данных, каталог технологий и API для добавления источников. Индексация здесь ещё не выполняется — источник просто создаётся со статусом `pending`.

## Шаги

1. **Миграции**
   - [ ] `technologies` (id, name, slug unique, description, created_at)
   - [ ] `sources` (type enum `web|pdf|markdown`, title, source_url, file_name, status enum, last_indexed_at, active_index_version_id, created_at, updated_at)
   - [ ] `index_versions` (status enum `staging|active|failed|superseded`, embedding_model, chunk_count, error_message, created_at, completed_at)
   - [ ] `document_chunks` (с `embedding vector(EMBEDDING_DIM)`, JSONB metadata, unique `(index_version_id, chunk_index)`) — таблицу создать сейчас, наполнять в фазе 3
   - [ ] Индексы по `technology_id`, `source_id`, `index_version_id`
   - [ ] Таблицу истории чатов **не** создавать
2. **Domain и репозитории**
   - [ ] Сущности и value objects в `domain/`
   - [ ] Интерфейсы репозиториев, реализация в `infrastructure/`
3. **Seed каталога**
   - [ ] Файл `seed/technologies.(yaml|json)`; список согласовать с пользователем (открытое решение №4)
   - [ ] Идемпотентная загрузка при старте или отдельной командой
   - [ ] Расширение каталога не требует правок логики чата
4. **API технологий**
   - [ ] `GET /api/v1/technologies`
   - [ ] `POST /api/v1/technologies` — валидация name, slug (формат + уникальность)
5. **API источников**
   - [ ] `GET /api/v1/technologies/{id}/sources`
   - [ ] `GET /api/v1/sources/{id}`
   - [ ] `POST /api/v1/technologies/{id}/sources/url` — валидация схемы URL (http/https), создание источника со статусом `pending`. Полный SSRF-guard подключается в фазе 3
   - [ ] `POST /api/v1/technologies/{id}/sources/upload` — multipart
6. **Валидация загрузок**
   - [ ] Проверка расширения **и** содержимого (magic bytes для PDF, декодируемый UTF-8 для Markdown)
   - [ ] Лимит размера из конфигурации, чтение потоком с обрывом при превышении
   - [ ] Пустые файлы отклоняются
   - [ ] Имя файла санитизируется; на диск сохраняется под сгенерированным именем
   - [ ] Коды ошибок: `UNSUPPORTED_FILE_TYPE`, `FILE_TOO_LARGE`, `INVALID_INPUT`
7. **Тесты**
   - [ ] CRUD технологий, уникальность slug
   - [ ] Загрузка: допустимые и недопустимые файлы, переименованный `.exe` как `.pdf`
   - [ ] Источник привязывается к нужной технологии

## Результат фазы

- Схема БД и миграции
- Каталог с seed-данными
- Рабочие эндпоинты технологий и источников (без индексации)

## Критерии приёмки

- [ ] Пользователь видит список технологий (FR-01)
- [ ] Пустой каталог и ошибки возвращают понятный JSON-ответ
- [ ] Неподдерживаемый формат даёт `UNSUPPORTED_FILE_TYPE`
- [ ] Каждый источник отображает статус (FR-02)
- [ ] Нет таблиц истории чатов

## Риски и заметки

- Предположение (FR-02): URL должен быть доступен без авторизации.
- Решите, где хранить загруженные файлы (volume в Docker) и когда их удалять.
