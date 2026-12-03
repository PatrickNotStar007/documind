# Phase 3 — Ingestion

**Spec:** FR-03, FR-04, FR-05, NFR-02, NFR-04, sections 7.1, 7.2
**Depends on:** phase 2
**Goal:** turn a source (URL, PDF, Markdown) into chunks with embeddings in pgvector, safely and idempotently.

## Steps

1. **Interfaces (domain)**
   - [ ] `SourceLoader`, `DocumentParser`, `Chunker`
   - [ ] `EmbeddingProvider` (`embed_documents`, `embed_query`, `dimension`, `model_name`)
   - [ ] One internal error type `EMBEDDING_PROVIDER_ERROR`
   - [ ] Deterministic `FakeEmbeddingProvider` for tests
2. **SSRF guard — do this first**
   - [ ] `http`/`https` only
   - [ ] Resolve DNS and check **every** returned IP: block loopback, private, link-local, metadata (169.254.169.254), multicast, reserved, and IPv6 equivalents
   - [ ] Validate every redirect (cap the number of redirects)
   - [ ] Connect to the validated IP (defends against DNS rebinding)
   - [ ] Limits on download size and time; restrict content-type
   - [ ] Violation → `URL_NOT_ALLOWED`; network/timeout → `SOURCE_FETCH_FAILED`
3. **Web loader and crawler (FR-03)**
   - [ ] Start from the root URL; follow links only within the start URL's domain
   - [ ] Config-driven limits: depth, page count, size, delay between requests
   - [ ] Honor robots.txt (policy is open decision #5)
   - [ ] URL normalization, deduplication, canonical URL
   - [ ] Extract main text and headings, drop navigation/menus/footers (trafilatura or readability)
   - [ ] Metadata: URL, title, technology, source, indexing time
4. **PDF and Markdown (FR-04)**
   - [ ] PDF → text per page, keep page numbers
   - [ ] Markdown → keep heading hierarchy and code blocks
   - [ ] Empty or unreadable file → `DOCUMENT_PARSE_FAILED` with an explanation
5. **Normalization and chunking (7.1)**
   - [ ] Normalizer: whitespace, line breaks, junk characters
   - [ ] Chunks ~600 tokens, overlap ~100 (from config)
   - [ ] Boundaries at headings, paragraphs, code blocks; don't split a code block unless needed
   - [ ] Per-chunk metadata: heading path, URL, page number, content type, `index_version_id`
6. **Versioned indexing (FR-05)**
   - [ ] Create an `index_version` with status `staging`
   - [ ] Write chunks and embeddings into it (in batches)
   - [ ] In **one transaction**: mark the new version `active`, the old one `superseded`, update `sources.active_index_version_id`, `last_indexed_at`, status `ready`
   - [ ] On failure → version `failed` with `error_message`; the previous active version stays untouched
   - [ ] Re-indexing creates no duplicates (new version, clean up old ones after success)
   - [ ] Never mix embeddings from different models in an active index; changing the model → full re-index (7.2)
7. **Triggering and statuses**
   - [ ] Background execution (e.g. `BackgroundTasks` or a simple queue — record the choice in `decisions.md`)
   - [ ] Indexing starts when a source is added
   - [ ] `POST /api/v1/sources/{id}/reindex` → returns version id and status
   - [ ] Guard against concurrent indexing of the same source
   - [ ] On app startup: stuck `processing` → `failed`
   - [ ] Status `ready` only after all stages complete (NFR-02)
8. **Tests**
   - [ ] Unit: SSRF guard (private IP, redirect to an internal address, DNS to an internal IP), parsers, chunker, metadata preservation
   - [ ] Integration: source → chunks → embeddings → pgvector
   - [ ] Re-index without duplicates
   - [ ] **A failed re-index keeps the previous active version**
   - [ ] Local test HTTP server with fixtures (no real internet)

## Deliverables

- Working pipeline for web/PDF/Markdown
- SSRF guard with tests
- Versioned index, safe re-indexing

## Acceptance criteria

- [ ] A source goes `pending → processing → ready` (or `failed` with a reason)
- [ ] Chunks carry metadata (heading, URL/page, index version)
- [ ] Re-indexing creates no duplicates
- [ ] A failed re-index does not destroy the last good version
- [ ] Requests to loopback/private/metadata addresses are blocked

## Risks and notes

- The real embedding provider isn't chosen yet. The pipeline must work on the Fake provider; the real adapter plugs in later without logic changes.
- JavaScript-heavy sites may yield empty text — return a clear error instead of a "successful" empty index.
