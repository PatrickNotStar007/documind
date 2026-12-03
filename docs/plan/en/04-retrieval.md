# Phase 4 — Retrieval

**Spec:** FR-06 (retrieval part), FR-08, section 7.3, rules 6.1
**Depends on:** phase 3
**Goal:** reliable vector search strictly scoped to the selected technology and active index versions.

## Steps

1. **Service interface**
   - [ ] `RetrievalService.search(technology_id, question) -> RetrievedChunks`
   - [ ] Result: chunks + score + metadata (source_id, chunk_id, title, url, page, heading)
2. **Query embedding**
   - [ ] Use `EmbeddingProvider.embed_query`
   - [ ] Verify model/dimension match the active index's model
3. **pgvector search**
   - [ ] Cosine distance, ordered by closeness
   - [ ] JOIN `sources` and `index_versions`: only `status = 'active'` and `sources.status = 'ready'`
   - [ ] Mandatory `technology_id` filter
   - [ ] Index (HNSW or IVFFlat) via migration; confirm the planner uses it
4. **Parameters**
   - [ ] `RETRIEVAL_TOP_K` (default 6) and `RETRIEVAL_MIN_SCORE` from config
   - [ ] Convert distance → a readable score; document the formula
5. **Edge cases**
   - [ ] Technology has no indexed sources → `NO_INDEXED_DOCUMENTS`
   - [ ] No chunk passes the threshold → empty result (not an error); the decision goes to phase 5
   - [ ] Multiple sources per technology: results are merged
6. **Tests**
   - [ ] **Chunks from another technology are never returned** (two datasets, identical text)
   - [ ] `superseded`/`failed`/`staging` versions never appear
   - [ ] During a re-index, results use the previous active version
   - [ ] Threshold and top-K come from config
   - [ ] Small set of questions with a known expected chunk

## Deliverables

- `RetrievalService` with tests
- Migration with the vector index

## Acceptance criteria

- [ ] Selecting a technology defines the search scope
- [ ] Every query is filtered by `technology_id` and the active version
- [ ] No chunks from another technology
- [ ] An empty index is handled via `NO_INDEXED_DOCUMENTS`

## Risks and notes

- Score thresholds depend on the embedding model; tune them in phase 7 against the eval set, not by eye.
- The initial top-K of 5–8 is an assumption to be validated.
