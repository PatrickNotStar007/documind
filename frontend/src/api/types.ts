/** API contract types (SPEC section 9). Field names mirror the backend schemas. */

/** Shape of a successful GET /api/v1/health response. */
export type HealthResponse = {
  status: 'ok'
  database: 'ok'
  version: string
}

export type SourceType = 'web' | 'pdf' | 'markdown'

export type SourceStatus = 'pending' | 'processing' | 'ready' | 'failed'

export type IndexVersionStatus = 'staging' | 'active' | 'failed' | 'superseded'

/** One catalog entry (GET /api/v1/technologies). */
export type Technology = {
  id: string
  name: string
  slug: string
  description: string | null
  created_at: string
}

/** One documentation source and its indexing status. */
export type Source = {
  id: string
  technology_id: string
  source_type: SourceType
  title: string
  source_url: string | null
  file_name: string | null
  status: SourceStatus
  last_indexed_at: string | null
  active_index_version_id: string | null
  created_at: string
  updated_at: string
}

/** Request body of POST /api/v1/answers. */
export type AnswerRequest = {
  technology_id: string
  question: string
}

/** One verified citation returned by POST /api/v1/answers. */
export type AnswerSource = {
  source_id: string
  chunk_id: string
  title: string
  url: string | null
  page: number | null
  quote: string
}

/** Grounded answer, partial answer or explicit insufficient-context result. */
export type AnswerResponse = {
  answer: string
  insufficient_context: boolean
  limitations: string[]
  sources: AnswerSource[]
}

/** Result of POST /api/v1/sources/{source_id}/reindex. */
export type ReindexResponse = {
  source_id: string
  index_version_id: string
  version_status: IndexVersionStatus
  source_status: SourceStatus
}

/** Error envelope used by every API error response (SPEC section 11). */
export type ApiErrorBody = {
  error: {
    code: string
    message: string
  }
}
