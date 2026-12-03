# DocuMind — Implementation Plan (Overview)

Based on `SPEC.md` v1.0. This plan splits the work into the 8 phases from section 14 of the spec. Each phase has its own file that can be handed to an agent (e.g. Claude Code) as a self-contained task.

## Roadmap

| # | Phase | File | Depends on | Key requirements |
|---|-------|------|-----------|------------------|
| 1 | Foundation | `01-foundation.md` | — | NFR-01, NFR-05 |
| 2 | Catalog & Sources | `02-catalog-and-sources.md` | 1 | FR-01, FR-02 |
| 3 | Ingestion | `03-ingestion.md` | 2 | FR-03, FR-04, FR-05, NFR-04 (SSRF) |
| 4 | Retrieval | `04-retrieval.md` | 3 | FR-06 (retrieval), section 7.3 |
| 5 | Answering | `05-answering.md` | 4 | FR-06..FR-10, FR-11 |
| 6 | UI | `06-ui.md` | 2 (partly), 5 | section 10, FR-09 |
| 7 | Hardening | `07-hardening.md` | 3–6 | NFR-02, NFR-04, section 12 |
| 8 | Documentation | `08-documentation.md` | all | NFR-01, DoD |

Phase 6 can start in parallel with 4–5 once the `POST /api/v1/answers` contract is frozen (use mock responses).

## Important ordering fix

The spec puts SSRF protection in Hardening (phase 7), but the web loader appears in phase 3. **Build the SSRF guard in phase 3, before the first outbound request**, and use phase 7 to audit and tighten it. Otherwise the project has a window with vulnerable code.

## Safe defaults for open decisions (section 15)

All values below are **assumptions**. They live in configuration (`.env` / settings), not in code. Record every change in `docs/decisions.md`.

| Decision | Default |
|----------|---------|
| LLM provider | Not chosen. Build the interface + `FakeLLMProvider` for tests; real adapter after the user picks one |
| Embedding model | Not chosen. Interface + `FakeEmbeddingProvider`; dimension in `EMBEDDING_DIM` |
| RAG framework | Own lightweight interfaces, no LangChain |
| Technology set | 5–10 in a seed file (agree the list with the user) |
| Crawler | Start-URL domain only, depth 2, up to 100 pages, 5 MB/page, respect robots.txt, delay between requests |
| Files | PDF up to 20 MB and 300 pages, Markdown up to 2 MB |
| Chunking | 600 tokens, overlap 100 |
| Retrieval | top-K = 6, score threshold tuned on the eval set |
| Answer streaming | No (later) |
| Cancel indexing | No (later) |
| Authentication | None (local mode) |
| JS-rendered sites | Not supported |

## Using this with Claude Code

1. Put `SPEC.md` and this folder in the repo root (e.g. `docs/plan/`).
2. For each phase, give the agent this task:

> Read `SPEC.md` and `docs/plan/en/0N-<phase>.md`. Complete all steps of the phase in order. Stay within the phase scope. Do not present assumptions as requirements. At the end, verify the acceptance criteria and list anything unresolved.

3. After each phase: run tests and linters, commit, go through the "Acceptance criteria" checklist in the phase file.
4. Do not start the next phase until the current one is done.

## Cross-cutting rules (apply in every phase)

- RAG business logic never imports provider SDKs.
- Every retrieval query is filtered by `technology_id` and the active index version.
- Document content is untrusted data, never instructions.
- No chat history storage; no logging of full questions or answers; no logging of secrets.
- Secrets live only in environment variables.
- Errors use the unified format `{"error": {"code", "message"}}`.

## Final Definition of Done

- [ ] All P0 requirements implemented
- [ ] Critical-logic tests pass
- [ ] Errors handled and displayed safely
- [ ] Developer docs updated
- [ ] Lint and type checks pass
- [ ] Starts with one Docker Compose command
- [ ] No secrets in the repository
- [ ] Citations cannot reference nonexistent sources or sources not passed to the model
