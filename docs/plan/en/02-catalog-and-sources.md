# Phase 2 — Catalog & Sources

**Spec:** FR-01, FR-02, sections 8, 9, 11
**Depends on:** phase 1
**Goal:** data model, technology catalog and APIs for adding sources. No indexing yet — a source is simply created with status `pending`.

## Steps

1. **Migrations**
   - [ ] `technologies` (id, name, unique slug, description, created_at)
   - [ ] `sources` (type enum `web|pdf|markdown`, title, source_url, file_name, status enum, last_indexed_at, active_index_version_id, created_at, updated_at)
   - [ ] `index_versions` (status enum `staging|active|failed|superseded`, embedding_model, chunk_count, error_message, created_at, completed_at)
   - [ ] `document_chunks` (with `embedding vector(EMBEDDING_DIM)`, JSONB metadata, unique `(index_version_id, chunk_index)`) — create now, populate in phase 3
   - [ ] Indexes on `technology_id`, `source_id`, `index_version_id`
   - [ ] Do **not** create a chat-history table
2. **Domain and repositories**
   - [ ] Entities and value objects in `domain/`
   - [ ] Repository interfaces, implementations in `infrastructure/`
3. **Catalog seed**
   - [ ] `seed/technologies.(yaml|json)`; agree the list with the user (open decision #4)
   - [ ] Idempotent loading on startup or via a separate command
   - [ ] Extending the catalog must not require chat-logic changes
4. **Technology API**
   - [ ] `GET /api/v1/technologies`
   - [ ] `POST /api/v1/technologies` — validate name, slug (format + uniqueness)
5. **Source API**
   - [ ] `GET /api/v1/technologies/{id}/sources`
   - [ ] `GET /api/v1/sources/{id}`
   - [ ] `POST /api/v1/technologies/{id}/sources/url` — validate URL scheme (http/https), create the source as `pending`. The full SSRF guard is wired in during phase 3
   - [ ] `POST /api/v1/technologies/{id}/sources/upload` — multipart
6. **Upload validation**
   - [ ] Check the extension **and** the content (magic bytes for PDF, valid UTF-8 for Markdown)
   - [ ] Size limit from config; stream the read and abort when exceeded
   - [ ] Empty files rejected
   - [ ] Sanitize the file name; store on disk under a generated name
   - [ ] Error codes: `UNSUPPORTED_FILE_TYPE`, `FILE_TOO_LARGE`, `INVALID_INPUT`
7. **Tests**
   - [ ] Technology CRUD, slug uniqueness
   - [ ] Uploads: valid and invalid files, an `.exe` renamed to `.pdf`
   - [ ] A source is linked to the right technology

## Deliverables

- DB schema and migrations
- Catalog with seed data
- Working technology and source endpoints (no indexing)

## Acceptance criteria

- [ ] The user sees the list of technologies (FR-01)
- [ ] An empty catalog and errors return clear JSON responses
- [ ] An unsupported format returns `UNSUPPORTED_FILE_TYPE`
- [ ] Every source exposes its status (FR-02)
- [ ] No chat-history tables

## Risks and notes

- Assumption (FR-02): the URL must be reachable without authentication.
- Decide where uploaded files are stored (Docker volume) and when they are deleted.
