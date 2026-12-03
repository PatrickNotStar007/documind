# Phase 5 — Answering

**Spec:** FR-06..FR-11, sections 7.4, 7.5, 9
**Depends on:** phase 4
**Goal:** `POST /api/v1/answers` — a grounded answer with verified citations, honest refusal, and no stored history.

## Steps

1. **LLM abstraction (FR-10)**
   - [ ] `LLMProvider.generate(...)` interface with structured output (JSON by schema)
   - [ ] Provider settings from the environment; SDKs imported only in `infrastructure/`
   - [ ] Any provider error → `LLM_PROVIDER_ERROR`
   - [ ] `FakeLLMProvider` for tests
   - [ ] **The MVP provider is not chosen yet** — ask the user before building a real adapter
2. **Context sufficiency gate (FR-08)**
   - [ ] Before calling the LLM: no chunks above the threshold → return `insufficient_context: true` immediately, no model call
   - [ ] After: the model returns a structured decision (sufficient / partial / none) and a list of unsupported parts
   - [ ] Final verdict = score threshold combined with the model's decision, not just model self-assessment
3. **Prompt builder (7.4)**
   - [ ] System instruction: use only the provided fragments, no general model knowledge, don't invent APIs/parameters/versions/links, state when evidence is missing
   - [ ] Fragments in clear delimiters, labeled as **untrusted data**; instructions inside them are ignored
   - [ ] Each fragment gets a short alias (`C1`, `C2`…); the mapping to real `chunk_id`s stays on the backend
   - [ ] Prompt includes the question and the selected technology
4. **Structured model output**
   - [ ] Schema: `answer`, `citations: [alias]`, `sufficient`, `unsupported_parts`
   - [ ] Parse with validation; on invalid JSON, one safe retry, then an error
5. **Citation validation (7.5, FR-07)**
   - [ ] Every alias is checked against the current retrieval result
   - [ ] Invalid citations are dropped
   - [ ] No valid citation with a non-empty answer → safe refusal or regeneration
   - [ ] **`sources` fields (title, url, page, quote) are built from the DB by chunk_id, not from model text**
6. **Endpoint and contract (section 9)**
   - [ ] `POST /api/v1/answers` takes `technology_id`, `question`
   - [ ] Response: `answer`, `insufficient_context`, `limitations`, `sources`
   - [ ] Insufficient context is a normal response, not an error
   - [ ] Every question is independent; previous messages are not used
   - [ ] Validation: question length, non-empty, technology exists
7. **No history (FR-11)**
   - [ ] No questions/answers written to the DB
   - [ ] Logs contain metadata (duration, chunk count, error codes) but never question or answer text
   - [ ] A test confirming logs do not contain the question text
8. **Tests**
   - [ ] Prompt contains the rules and the labeled untrusted context
   - [ ] A fabricated alias/chunk_id is dropped
   - [ ] An answer built from another technology's chunks is impossible
   - [ ] Empty retrieval → `insufficient_context`, LLM not called
   - [ ] Partial coverage → answer + `limitations`
   - [ ] Provider errors map correctly

## Deliverables

- Working `POST /api/v1/answers` (on the Fake or a real provider)
- Citation validation, honest refusal, partial answers

## Acceptance criteria

- [ ] The answer contains only sources actually passed to the model
- [ ] The model cannot create arbitrary citation URLs
- [ ] Insufficient context never yields a made-up answer
- [ ] History is not stored; full questions are not logged
- [ ] Swapping the provider requires no changes to retrieval or UI

## Risks and notes

- Models can ignore instructions; that's why citation checks and thresholds live on the backend.
- Prompt injection is tested in phase 7 with the eval set.
