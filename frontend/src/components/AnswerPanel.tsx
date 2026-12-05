import { useEffect, useRef } from 'react'

import type { AnswerResponse } from '../api/types'
import { CitationList } from './CitationList'

export type AnswerState =
  | { kind: 'initial' }
  | { kind: 'loading' }
  | { kind: 'answer'; result: AnswerResponse }
  | { kind: 'no-indexed-docs' }
  | { kind: 'error'; message: string }

type AnswerPanelProps = {
  state: AnswerState
  hasTechnology: boolean
  onRetry: () => void
}

/** Answer area with the UI states from SPEC section 10. */
export function AnswerPanel({ state, hasTechnology, onRetry }: AnswerPanelProps) {
  const headingRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    if (state.kind === 'answer') {
      headingRef.current?.focus()
    }
  }, [state])

  if (state.kind === 'initial') {
    return (
      <section className="answer" aria-label="Answer">
        <p className="empty-note">
          {hasTechnology
            ? 'Ask a question. The answer appears here with the passages that support it.'
            : 'Select a technology to begin. Answers appear here with the passages that support them.'}
        </p>
      </section>
    )
  }

  if (state.kind === 'loading') {
    return (
      <section className="answer" aria-label="Answer" aria-busy="true">
        <p className="status-line" role="status">
          Searching indexed documentation and preparing an answer…
        </p>
      </section>
    )
  }

  if (state.kind === 'no-indexed-docs') {
    return (
      <section className="answer" aria-label="Answer">
        <div className="callout callout--warn">
          <h3 className="answer__heading">No indexed documentation</h3>
          <p>
            This technology has no active index yet. Add a source in the Sources panel, wait for
            indexing to finish, then ask again.
          </p>
          <button type="button" className="button button--quiet" onClick={onRetry}>
            Try again
          </button>
        </div>
      </section>
    )
  }

  if (state.kind === 'error') {
    return (
      <section className="answer" aria-label="Answer">
        <div className="callout callout--danger" role="alert">
          <h3 className="answer__heading">Could not get an answer</h3>
          <p>{state.message}</p>
          <button type="button" className="button button--quiet" onClick={onRetry}>
            Try again
          </button>
        </div>
      </section>
    )
  }

  const { result } = state

  if (result.insufficient_context) {
    return (
      <section className="answer" aria-label="Answer" aria-live="polite">
        <div className="callout callout--warn">
          <h3 className="answer__heading" ref={headingRef} tabIndex={-1}>
            Not enough context
          </h3>
          <p>{result.answer}</p>
          <p className="hint">
            Try a narrower question, or add more documentation for this technology.
          </p>
        </div>
      </section>
    )
  }

  const isPartial = result.limitations.length > 0

  return (
    <section className="answer" aria-label="Answer" aria-live="polite">
      <div className="answer__head">
        <h3 className="answer__heading" ref={headingRef} tabIndex={-1}>
          Answer
        </h3>
        {isPartial && <span className="tag tag--warn">Partial answer</span>}
      </div>

      {isPartial && (
        <div className="callout callout--warn">
          <p className="callout__title">The documentation did not confirm every part.</p>
          <ul className="callout__list">
            {result.limitations.map((limitation, index) => (
              <li key={`${index}-${limitation}`}>{limitation}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Plain text only: model output is never interpreted as HTML. */}
      <p className="answer__text">{result.answer}</p>

      {result.sources.length > 0 && <CitationList sources={result.sources} />}
    </section>
  )
}
