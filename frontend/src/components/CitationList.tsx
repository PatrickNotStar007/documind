import { useId } from 'react'

import type { AnswerSource } from '../api/types'
import { safeHttpUrl } from '../lib/url'

type CitationListProps = {
  sources: AnswerSource[]
}

/** Verified citations; links are rendered only for safe http(s) URLs (FR-09). */
export function CitationList({ sources }: CitationListProps) {
  const headingId = useId()

  return (
    <section className="citations" aria-labelledby={headingId}>
      <h4 className="answer__subheading" id={headingId}>
        Sources
      </h4>
      <ol className="citation-list">
        {sources.map((source) => {
          const url = safeHttpUrl(source.url)
          return (
            <li className="citation" key={`${source.source_id}:${source.chunk_id}`}>
              <div className="citation__head">
                {url ? (
                  <a href={url} target="_blank" rel="noopener noreferrer">
                    {source.title}
                  </a>
                ) : (
                  <span>{source.title}</span>
                )}
                {source.page !== null && <span className="citation__page">Page {source.page}</span>}
              </div>
              <blockquote className="citation__quote">{source.quote}</blockquote>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
