# Phase 8 — Documentation

**Spec:** NFR-01, section 13 (DoD), section 15
**Depends on:** all previous phases
**Goal:** any developer can run, understand and extend the project from the docs alone.

## Steps

1. **README.md**
   - [ ] What DocuMind is (short), a screenshot or UI description
   - [ ] Requirements (Docker, versions)
   - [ ] Quick start: copy `.env.example` → `.env`, fill it in, **one start command**
   - [ ] How to add a source and ask the first question
2. **`.env.example`**
   - [ ] Every variable with comments: DB, LLM provider, embedding provider, `EMBEDDING_DIM`, file and crawler limits, chunking, top-K, thresholds
   - [ ] No real secrets
3. **Troubleshooting**
   - [ ] DB won't start / `vector` extension missing
   - [ ] Wrong embedding dimension (re-index required)
   - [ ] Source stuck in `processing` / `failed`
   - [ ] A site won't index (JS, auth, robots.txt)
   - [ ] LLM/embedding provider errors, bad API key
4. **Developer docs (`docs/`)**
   - [ ] `architecture.md`: layers, services, ingestion and answering data flow
   - [ ] `adding-a-provider.md`: how to add an LLM or embedding provider
   - [ ] `adding-a-technology.md`: how to extend the catalog
   - [ ] `testing.md`: how to run unit, integration, eval
   - [ ] `security.md`: SSRF policy, limits, handling untrusted content
5. **Decisions register**
   - [ ] Update `docs/decisions.md`: what is decided, what remains open (section 15)
   - [ ] For each assumption — its current value and where to configure it
6. **Final DoD check (section 13)**
   - [ ] Clean machine / fresh clone: follow the README literally
   - [ ] Lint, type checks, tests, eval — all green
   - [ ] No secrets in the repo
   - [ ] No chat-history tables
   - [ ] List of known limitations (JS sites, authenticated sites, single user)

## Deliverables

- README, `.env.example`, docs/, updated decisions register

## Acceptance criteria

- [ ] A newcomer runs the app from the README alone
- [ ] Every environment variable is documented
- [ ] Known limitations and open decisions are documented

## Risks and notes

- Don't promise in the docs anything outside the MVP (section 2.2).
