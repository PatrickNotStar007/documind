# Phase 1 — Foundation

**Spec:** NFR-01, NFR-05, sections 5, 6, 6.1
**Depends on:** —
**Goal:** a working empty skeleton: backend, frontend, DB with pgvector, started with one command, linters and CI in place.

## Steps

1. **Repository structure**
   - [ ] `backend/` with layers: `api/`, `application/`, `domain/`, `infrastructure/`
   - [ ] `frontend/` (React + TypeScript + Vite)
   - [ ] `docker-compose.yml`, `.env.example`, `.gitignore`, `docs/`
   - [ ] `docs/decisions.md` — decisions and assumptions register (copy section 15)
2. **Backend skeleton (FastAPI)**
   - [ ] App mounted under `/api/v1`
   - [ ] `GET /api/v1/health` (checks both the app and the DB)
   - [ ] Configuration via `pydantic-settings`: all limits and thresholds from the environment
   - [ ] Unified error handler → `{"error": {"code", "message"}}`, no stack traces exposed
   - [ ] Error code catalog (section 11) as an enum in `domain/`
3. **PostgreSQL + pgvector**
   - [ ] pgvector-enabled image, `CREATE EXTENSION vector` in a migration
   - [ ] Alembic for migrations
   - [ ] Pick async or sync DB access once and record it in `decisions.md`
   - [ ] Vector dimension comes from `EMBEDDING_DIM` (section 7.2)
4. **Frontend skeleton**
   - [ ] Vite + React + TS (strict mode)
   - [ ] Typed API client, dev proxy to the backend
   - [ ] Blank page that calls `/health` and shows the status
5. **Docker Compose**
   - [ ] Services: `db`, `backend`, `frontend`
   - [ ] Healthchecks; backend starts after the DB is ready
   - [ ] One documented start command (`docker compose up --build`)
6. **Code quality**
   - [ ] Backend: ruff (lint + format), mypy
   - [ ] Frontend: eslint, prettier, `tsc --noEmit`
   - [ ] pre-commit hooks
   - [ ] CI (e.g. GitHub Actions): lint, type check, tests
7. **Test scaffolding**
   - [ ] pytest + test DB (separate schema or container)
   - [ ] vitest for the frontend
   - [ ] One smoke test per side

## Deliverables

- Working `docker compose up` with three services
- Migrations applied automatically or with one command
- Empty skeleton with green CI

## Acceptance criteria

- [ ] `GET /api/v1/health` returns OK and confirms the DB connection
- [ ] The `vector` extension is created
- [ ] Linters and type checks pass locally and in CI
- [ ] No secrets in the repo; `.env.example` present
- [ ] The `api` layer contains no business logic (rule 6.1)

## Risks and notes

- The vector dimension is fixed in the pgvector schema. Until the embedding model is chosen, keep it in config and account for it when writing the migration.
- Do not add a chat-history table (FR-11).
