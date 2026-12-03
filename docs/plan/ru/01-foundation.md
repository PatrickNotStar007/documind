# Фаза 1 — Foundation

**Спецификация:** NFR-01, NFR-05, разделы 5, 6, 6.1
**Зависит от:** —
**Цель:** рабочий пустой каркас: backend, frontend, БД с pgvector, всё запускается одной командой, линтеры и CI настроены.

## Шаги

1. **Структура репозитория**
   - [ ] `backend/` с слоями: `api/`, `application/`, `domain/`, `infrastructure/`
   - [ ] `frontend/` (React + TypeScript + Vite)
   - [ ] `docker-compose.yml`, `.env.example`, `.gitignore`, `docs/`
   - [ ] `docs/decisions.md` — реестр решений и предположений (скопировать раздел 15)
2. **Backend-каркас (FastAPI)**
   - [ ] Приложение с префиксом `/api/v1`
   - [ ] `GET /api/v1/health` (проверка и приложения, и БД)
   - [ ] Конфигурация через `pydantic-settings`: все лимиты и пороги из окружения
   - [ ] Единый обработчик ошибок → формат `{"error": {"code", "message"}}`, без stack trace наружу
   - [ ] Каталог кодов ошибок (раздел 11) как enum в `domain/`
3. **PostgreSQL + pgvector**
   - [ ] Образ с pgvector, `CREATE EXTENSION vector` в миграции
   - [ ] Alembic для миграций
   - [ ] Асинхронный или синхронный доступ к БД — выбрать один и зафиксировать в `decisions.md`
   - [ ] Размерность вектора берётся из `EMBEDDING_DIM` (см. раздел 7.2)
4. **Frontend-каркас**
   - [ ] Vite + React + TS (strict mode)
   - [ ] API-клиент с типами, dev-прокси на backend
   - [ ] Пустая страница, которая вызывает `/health` и показывает статус
5. **Docker Compose**
   - [ ] Сервисы: `db`, `backend`, `frontend`
   - [ ] Healthchecks; backend стартует после готовности БД
   - [ ] Одна документированная команда запуска (`docker compose up --build`)
6. **Качество кода**
   - [ ] Backend: ruff (lint + format), mypy
   - [ ] Frontend: eslint, prettier, `tsc --noEmit`
   - [ ] pre-commit хуки
   - [ ] CI (например, GitHub Actions): lint, type check, тесты
7. **Каркас тестов**
   - [ ] pytest + тестовая БД (отдельная схема или контейнер)
   - [ ] vitest для frontend
   - [ ] Один smoke-тест на каждую сторону

## Результат фазы

- Работающий `docker compose up` с тремя сервисами
- Миграции применяются автоматически или одной командой
- Пустой каркас с зелёным CI

## Критерии приёмки

- [ ] `GET /api/v1/health` возвращает OK и подтверждает связь с БД
- [ ] Расширение `vector` создано
- [ ] Линтеры и type checks проходят локально и в CI
- [ ] В репозитории нет секретов, есть `.env.example`
- [ ] Слои `api` не содержат бизнес-логики (правило 6.1)

## Риски и заметки

- Размерность вектора фиксируется в схеме pgvector. Пока embedding-модель не выбрана, держите её в конфигурации и учитывайте при создании миграции.
- Не добавляйте таблицу истории чатов (FR-11).
