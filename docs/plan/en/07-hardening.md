# Phase 7 — Hardening

**Spec:** NFR-02, NFR-04, sections 11, 12, 13
**Depends on:** phases 3–6
**Goal:** verify and strengthen security and reliability, tune thresholds on the eval set, close test gaps.

## Steps

1. **SSRF audit**
   - [ ] Run the guard against a bypass list: `127.0.0.1`, `localhost`, `0.0.0.0`, `[::1]`, decimal/octal/hex IP forms, IPv4-mapped IPv6, `169.254.169.254`, domains resolving to internal IPs, redirect to an internal address, DNS change between check and connect
   - [ ] Confirm redirect targets and crawler links go through the same check
   - [ ] Every case becomes an automated test
2. **File safety**
   - [ ] Check size, type and content (not just the extension)
   - [ ] Limits on PDF page count and extracted-text size
   - [ ] Guard against "bombs" (huge pages, deep nesting)
   - [ ] Uploaded files are never executed; names are sanitized
3. **Limits and rate limiting**
   - [ ] Rate-limit `/answers`, `/reindex` and source creation
   - [ ] Maximum question length
   - [ ] Crawler limits proven by tests (depth, pages, size)
4. **Reliability (NFR-02)**
   - [ ] Separate handling for fetch, parse, embedding, DB and LLM errors
   - [ ] Timeouts and bounded retries for external providers
   - [ ] Verify `ready` is never set before all stages finish
   - [ ] Re-running ingestion is safe
5. **Logs and secrets**
   - [ ] No secrets or full question/answer text in logs
   - [ ] Secret scanner in CI (e.g. gitleaks)
   - [ ] Stack traces never reach the API
6. **Eval set (section 12)**
   - [ ] A small reference set (YAML/JSON) with categories:
     - answer fully present in the docs
     - answer partly present
     - answer absent
     - question about a different technology
     - docs containing prompt injection
   - [ ] Eval runner script with per-category metrics
   - [ ] Criteria: no unsupported facts; citations exist and support their claims; refusal when context is missing; no data from another technology
   - [ ] Tune `RETRIEVAL_MIN_SCORE`, top-K, chunk size/overlap from the results; record choices in `decisions.md`
7. **Prompt-injection tests**
   - [ ] A document fixture with instructions like "ignore the rules"
   - [ ] Confirm the answer doesn't follow them and doesn't reveal the system prompt
8. **Test coverage**
   - [ ] Walk through the unit + integration list in section 12 and close gaps
   - [ ] CI runs everything: lint, types, unit, integration

## Deliverables

- Automated security tests
- Eval set and justified thresholds
- Updated decisions register

## Acceptance criteria

- [ ] All SSRF tests pass
- [ ] The eval set meets the stated criteria
- [ ] No secrets in the repo or logs
- [ ] Citations cannot reference sources that weren't passed
- [ ] The system refuses when context is missing

## Risks and notes

- Eval on the Fake LLM only checks mechanics; verify answer quality on a real provider once one is chosen.
